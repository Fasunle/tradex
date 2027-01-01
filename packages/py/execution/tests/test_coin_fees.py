"""Fees taken in the coin (spec 020). The first tests are the real test trade of 2026-12-31."""

import contextlib
from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_EVEN, Decimal
from typing import Any

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from tradex_core.market import InstrumentRef
from tradex_execution.broker import BrokerUnavailableError
from tradex_execution.fees import (
    ALPACA_CRYPTO_FEES,
    after_fee,
    match_fees,
)
from tradex_execution.model import Fill, Order, OrderRole, OrderStatus, Side
from tradex_execution.oms import DuplicateOrderError
from tradex_execution.orders import protective_stop_id
from tradex_execution.positions import bot_pnl, open_positions
from tradex_execution.reconcile import Reconciler
from tradex_execution.testing import COIN, FINE_SPECS, STOCK, T0, Rig, make_rig

D = Decimal
STEP = D("0.000000001")
TAKER, MAKER = D("0.0025"), D("0.0015")
BOUGHT, RECEIVED, FEE = D("0.000391988"), D("0.000391008"), D("0.000000980")
PRICE = D("51023.54")


@pytest.fixture
def coin() -> Rig:
    return make_rig(cash=D(10_000_000), specs=FINE_SPECS, coin_fee_rate=TAKER)


def buy(rig: Rig, qty: Decimal = BOUGHT, *, key: str = "r1", bot: str = "b1") -> str:
    req = rig.entry(str(qty), str(PRICE), ref=COIN, stop="50001.51", key=key, bot=bot)
    rig.oms.submit(req)
    return req.client_order_id


def fill(rig: Rig) -> None:
    rig.broker.set_price("BTC/USD", PRICE)
    rig.oms.sync()


def order(rig: Rig, cid: str) -> Order:
    found = rig.store.get(cid)
    assert found is not None
    return found


def stops(rig: Rig) -> list[Order]:
    return [o for o in rig.oms.orders() if o.request.role is OrderRole.STOP]


def reconciler(rig: Rig) -> Reconciler:
    steps = {ref.symbol: spec.lot_step for ref, spec in FINE_SPECS.items()}
    return Reconciler(rig.oms, rig.broker, rig.gate, rig.clock, rig.events, lot_steps=steps)


# ------------------------------------------------------------------ the trade of 2026-12-31


def test_the_stop_covers_exactly_what_was_received(coin: Rig) -> None:
    cid = buy(coin)
    fill(coin)
    assert coin.broker.positions() == {"BTC/USD": RECEIVED}
    (stop,) = stops(coin)
    assert stop.status is OrderStatus.ACCEPTED
    assert stop.request.quantity == RECEIVED
    bought = order(coin, cid)
    assert (bought.filled_quantity, bought.fee_quantity, bought.held_quantity) == (
        BOUGHT,
        FEE,
        RECEIVED,
    )
    assert bought.average_price == PRICE  # what you paid per coin doesn't change
    assert bought.fees == 0  # the fee took no cash
    assert coin.oms.positions() == {"BTC/USD": RECEIVED}
    assert "unprotected" not in coin.events.kinds()
    assert (
        "coin_fee_booked",
        {"client_order_id": cid, "bot_id": "b1", "symbol": "BTC/USD", "fee_quantity": str(FEE)},
    ) in coin.events.events
    assert not reconciler(coin).run().halted
    assert coin.gate.halts == []


def test_an_exit_sells_everything_received_and_leaves_nothing(coin: Rig) -> None:
    buy(coin)
    fill(coin)
    sold = coin.oms.submit(coin.exit(str(BOUGHT), str(PRICE), ref=COIN))  # asks for too much
    assert sold.request.quantity == RECEIVED
    fill(coin)
    assert coin.broker.positions() == {}
    assert coin.oms.positions() == {}
    assert open_positions(coin.oms.orders()) == []
    assert not reconciler(coin).run().halted


def test_a_trade_booked_before_the_fix_is_repaired_on_the_next_sync(coin: Rig) -> None:
    """The state the real test left behind: filled, no fee, and a refused stop for it all."""
    cid = buy(coin)
    coin.broker.set_price("BTC/USD", PRICE)
    (fill_,) = coin.broker.fills(T0)
    old = replace(
        order(coin, cid),
        status=OrderStatus.FILLED,
        filled_quantity=BOUGHT,
        notional_filled=BOUGHT * PRICE,
        fill_ids=frozenset({fill_.fill_id}),
    )
    coin.store.put(old)
    coin.store.add_fill(fill_)
    refused = replace(
        coin.exit(str(BOUGHT), "49501.49", ref=COIN),
        client_order_id=protective_stop_id(cid, BOUGHT),
        role=OrderRole.STOP,
    )
    coin.store.put(Order(refused, OrderStatus.REJECTED, T0, T0))
    coin.oms.sync()
    assert coin.oms.positions() == {"BTC/USD": RECEIVED}
    working = [o for o in stops(coin) if o.is_open]
    assert [o.request.quantity for o in working] == [RECEIVED]


# ------------------------------------------------------------------ when it can't be measured yet


def test_the_stop_never_waits_for_the_fee(coin: Rig) -> None:
    cid = buy(coin)
    coin.broker.hidden_position = True  # the account doesn't show the coins yet
    fill(coin)
    assert order(coin, cid).fee_quantity == 0
    (stop,) = stops(coin)
    assert stop.status is OrderStatus.ACCEPTED
    assert stop.request.quantity == RECEIVED  # the highest fee is assumed
    coin.broker.hidden_position = False
    coin.oms.sync()
    assert order(coin, cid).fee_quantity == FEE
    assert len(stops(coin)) == 1


def test_a_lower_fee_than_assumed_does_not_place_a_second_stop(coin: Rig) -> None:
    coin.broker.coin_fee_rate = MAKER
    cid = buy(coin, D("1"))
    coin.broker.hidden_position = True
    fill(coin)
    assert [o.request.quantity for o in stops(coin)] == [D("0.9975")]
    coin.broker.hidden_position = False
    coin.oms.sync()
    coin.oms.sync()
    assert order(coin, cid).held_quantity == D("0.9985")
    assert [o.request.quantity for o in stops(coin)] == [D("0.9975")]


def test_an_exit_before_the_fee_is_known_never_asks_for_too_much(coin: Rig) -> None:
    buy(coin)
    coin.broker.hidden_position = True
    fill(coin)
    sold = coin.oms.submit(coin.exit(str(BOUGHT), str(PRICE), ref=COIN))
    assert sold.status is OrderStatus.ACCEPTED
    assert sold.request.quantity == RECEIVED


def test_an_unreadable_account_books_nothing_and_counts_an_error(coin: Rig) -> None:
    cid = buy(coin)
    fill_price = PRICE
    coin.broker.hidden_position = True
    coin.broker.set_price("BTC/USD", fill_price)
    coin.oms.sync()
    before = coin.gate.errors
    coin.broker.hidden_position = False
    coin.broker.fail_next = [BrokerUnavailableError("down")]
    coin.oms.settle_fees()
    assert coin.gate.errors == before + 1
    assert order(coin, cid).fee_quantity == 0


def test_nothing_is_booked_while_another_order_has_fills_we_have_not_seen(coin: Rig) -> None:
    first = buy(coin)
    coin.broker.hidden_position = True
    fill(coin)
    (stop,) = stops(coin)
    coin.broker.hidden_position = False
    coin.broker.set_price("BTC/USD", D("50000"))  # the stop fills at the broker, not booked yet
    assert coin.broker._orders[stop.client_order_id].status is OrderStatus.FILLED
    coin.oms.settle_fees()
    assert order(coin, first).fee_quantity == 0
    coin.oms.sync()  # now it is booked
    assert order(coin, first).fee_quantity == FEE
    assert coin.oms.positions() == {}


def test_nothing_is_booked_while_the_buy_can_still_fill_and_entries_stay_open(coin: Rig) -> None:
    coin.broker.max_fill = D("0.4")
    cid = buy(coin, D(1))
    fill(coin)
    assert order(coin, cid).status is OrderStatus.PARTIALLY_FILLED
    assert order(coin, cid).fee_quantity == 0
    report = reconciler(coin).run()
    assert not report.halted  # the fee explains it
    assert report.mismatches == ()
    assert "BTC/USD: the fee of a buy can't be booked yet" in report.notes
    coin.broker.force_position("BTC/USD", D("0.399") - D("0.0000001"))  # 1e-7 beyond the fee
    assert reconciler(coin).run().halted
    coin.broker.force_position("BTC/USD", D("0.4") + 2 * STEP)  # more than ours: never a fee
    assert reconciler(coin).run().halted
    coin.broker.force_position("BTC/USD", D("0.399"))
    fill(coin)
    fill(coin)
    assert order(coin, cid).fee_quantity == D("0.0025")


# ------------------------------------------------------------------ differences that aren't a fee


@pytest.mark.parametrize("off", [D("0.0000001"), D("0.00000001"), D("0.000000002")])
@pytest.mark.parametrize("sign", [1, -1])
def test_a_tiny_unexplained_difference_is_never_booked_and_halts(
    coin: Rig, off: Decimal, sign: int
) -> None:
    cid = buy(coin)
    coin.broker.set_price("BTC/USD", PRICE)
    coin.broker.force_position("BTC/USD", RECEIVED + sign * off)
    coin.oms.sync()
    assert order(coin, cid).fee_quantity == 0
    assert reconciler(coin).run().halted
    assert len(coin.gate.halts) == 1


def test_no_difference_or_missing_coins_are_not_a_fee(coin: Rig) -> None:
    cid = buy(coin)
    coin.broker.set_price("BTC/USD", PRICE)
    for quantity in (BOUGHT, D(0), BOUGHT * 2):
        coin.broker.force_position("BTC/USD", quantity)
        coin.oms.sync()
        assert order(coin, cid).fee_quantity == 0


def test_a_booked_fee_never_changes_again(coin: Rig) -> None:
    cid = buy(coin)
    fill(coin)
    coin.broker.force_position("BTC/USD", RECEIVED - FEE)  # looks exactly like a second fee
    coin.oms.sync()
    assert order(coin, cid).fee_quantity == FEE
    assert reconciler(coin).run().halted


def test_stocks_and_venues_without_coin_fees_are_untouched() -> None:
    rig = make_rig(specs=FINE_SPECS)
    rig.oms.submit(rig.entry("10", "100"))
    rig.broker.set_price("AAPL", D(100))
    cid = buy(rig)
    fill(rig)
    assert order(rig, cid).fee_quantity == 0
    assert rig.oms.positions() == {"AAPL": D(10), "BTC/USD": BOUGHT}
    assert [o.request.quantity for o in stops(rig) if o.request.ref == COIN] == [BOUGHT]
    paid = make_rig(specs=FINE_SPECS, coin_fee_rate=TAKER)
    assert paid.broker.coin_fees(STOCK.asset_class) is None
    assert paid.broker.coin_fees(COIN.asset_class) == ALPACA_CRYPTO_FEES


# ------------------------------------------------------------------ several bots, one coin


def test_each_bot_pays_the_fee_of_its_own_buy(coin: Rig) -> None:
    a = buy(coin, D("0.5"))
    fill(coin)
    b = buy(coin, D("0.25"), key="r2", bot="b2")
    fill(coin)
    assert order(coin, a).fee_quantity == D("0.00125")
    assert order(coin, b).fee_quantity == D("0.000625")
    assert sorted(o.request.quantity for o in stops(coin)) == [D("0.249375"), D("0.49875")]
    assert all(o.status is OrderStatus.ACCEPTED for o in stops(coin))
    assert coin.oms.positions() == coin.broker.positions()


def test_one_bots_exit_never_touches_the_other_bots_coins(coin: Rig) -> None:
    buy(coin, D("0.5"))
    fill(coin)
    buy(coin, D("0.25"), key="r2", bot="b2")
    fill(coin)
    sold = coin.oms.submit(coin.exit("0.75", str(PRICE), ref=COIN))
    assert sold.request.quantity == D("0.49875")
    fill(coin)
    assert coin.broker.positions() == {"BTC/USD": D("0.249375")}


def test_a_sold_entrys_stop_never_lands_on_a_later_position(coin: Rig) -> None:
    """Its stop was refused, the bot sold, then the lower fee was booked. The next buy must get
    its own stop, not the old one far above it."""
    coin.broker.coin_fee_rate = MAKER
    buy(coin, D(1))
    coin.broker.hidden_position = True
    coin.broker.reject_stops = True
    fill(coin)
    coin.oms.submit(coin.exit("1", str(PRICE), ref=COIN))
    coin.broker.set_price("BTC/USD", PRICE)
    coin.broker.reject_stops = False
    coin.broker.hidden_position = False
    coin.oms.sync()
    assert coin.oms.positions() == {"BTC/USD": D("0.001")}
    later = coin.entry("2", "40000", ref=COIN, stop="39000", key="r2")
    coin.oms.submit(later)
    coin.broker.set_price("BTC/USD", D(40000))
    coin.oms.sync()
    working = [(o.request.quantity, o.request.stop_price) for o in stops(coin) if o.is_open]
    assert working == [(D("1.997"), D(39000))]


def test_an_account_that_wrongly_shows_nothing_can_mislead_us_but_never_silently(
    coin: Rig,
) -> None:
    """Selling the safe quantity leaves exactly the 0.25% fee in our records. If the account then
    hides the coins a lower fee left, that looks like the fee. Once it shows them, we halt."""
    coin.broker.coin_fee_rate = MAKER
    cid = buy(coin, D(1))
    coin.broker.hidden_position = True
    fill(coin)
    coin.oms.submit(coin.exit("1", str(PRICE), ref=COIN))
    fill(coin)
    assert order(coin, cid).fee_quantity == D("0.0025")
    coin.broker.hidden_position = False
    assert coin.broker.positions() == {"BTC/USD": D("0.001")}
    assert reconciler(coin).run().halted
    assert coin.gate.halts == ["BTC/USD: ours 0, broker 0.001000000"]


# ------------------------------------------------------------------ cases mutation testing found


def test_two_bots_with_the_same_quantity_each_get_their_own_stop(coin: Rig) -> None:
    buy(coin, D(1))
    fill(coin)
    buy(coin, D(1), key="r2", bot="b2")
    fill(coin)
    working = [(o.request.bot_id, o.request.quantity) for o in stops(coin) if o.is_open]
    assert sorted(working) == [("b1", D("0.9975")), ("b2", D("0.9975"))]


def test_a_sale_we_have_not_seen_is_never_taken_for_a_higher_fee(coin: Rig) -> None:
    """0.15% fee + 0.1% sold = exactly the 0.25% fee."""
    coin.broker.coin_fee_rate = MAKER
    cid = buy(coin, D(1))
    coin.broker.hidden_position = True
    fill(coin)
    coin.oms.submit(coin.exit("1", str(PRICE), ref=COIN))
    coin.broker.max_fill = D("0.001")
    coin.broker.set_price("BTC/USD", PRICE)  # part of the exit fills; we haven't synced
    coin.broker.hidden_position = False
    assert D(1) - coin.broker.positions()["BTC/USD"] == TAKER
    coin.oms.settle_fees()
    assert order(coin, cid).fee_quantity == 0
    coin.oms.sync()
    assert order(coin, cid).fee_quantity == MAKER


@pytest.mark.parametrize("known", [True, False])
@pytest.mark.parametrize("rate", [TAKER, MAKER])
def test_a_stop_cancelled_for_an_exit_never_comes_back(
    coin: Rig, known: bool, rate: Decimal
) -> None:
    coin.broker.coin_fee_rate = rate
    buy(coin, D(1))
    coin.broker.hidden_position = not known
    fill(coin)
    (stop,) = stops(coin)
    sold = coin.oms.submit(coin.exit("0.5", "60000", ref=COIN))  # rests above the market
    coin.broker.hidden_position = False
    for _ in range(3):
        coin.oms.sync()
    assert sold.is_open
    coin.oms.cancel(sold.client_order_id)
    coin.oms.sync()
    assert [o.client_order_id for o in stops(coin)] == [stop.client_order_id]
    assert not order(coin, stop.client_order_id).is_open


def test_no_stop_is_added_on_top_of_a_working_exit(coin: Rig) -> None:
    """Both could sell: together more than the bot holds."""
    coin.broker.coin_fee_rate = MAKER
    buy(coin, D(1))
    coin.broker.hidden_position = True
    coin.broker.reject_stops = True
    fill(coin)
    coin.oms.submit(coin.exit("0.5", "60000", ref=COIN))
    coin.broker.reject_stops = False
    coin.broker.hidden_position = False
    coin.events.events.clear()
    coin.oms.sync()  # the fee is booked, so the stop would now have another quantity
    assert not [o for o in stops(coin) if o.is_open]
    assert "unprotected" in coin.events.kinds()


def test_a_coin_that_is_still_filling_does_not_hold_up_another() -> None:
    eth = InstrumentRef("ETH/USD", "alpaca", COIN.asset_class)
    specs = {**FINE_SPECS, eth: replace(FINE_SPECS[COIN], ref=eth)}
    rig = make_rig(cash=D(10_000_000), specs=specs, coin_fee_rate=TAKER)
    btc = buy(rig, D(1))
    rig.oms.submit(rig.entry("2", "3000", ref=eth, stop="2900", key="r2"))
    rig.broker.max_fill = D("0.5")
    rig.broker.set_price("BTC/USD", PRICE)
    rig.broker.max_fill = None
    rig.broker.set_price("ETH/USD", D(3000))
    rig.oms.sync()
    assert order(rig, btc).is_open
    assert order(rig, btc).fee_quantity == 0
    assert rig.oms.positions()["ETH/USD"] == D("1.995")
    assert [o.request.quantity for o in stops(rig)] == [D("1.995")]


def test_the_fee_is_kept_on_every_fill(coin: Rig) -> None:
    coin.broker.max_fill = D("0.6")
    cid = buy(coin, D(1))
    fill(coin)
    fill(coin)
    fees = sorted(f.fee_quantity for f in coin.store.fills_of(cid))
    assert fees == [D("0.001"), D("0.0015")]


# ------------------------------------------------------------------ the switch


def test_with_the_switch_off_no_coin_is_bought(coin: Rig) -> None:
    rig = make_rig(specs=FINE_SPECS, coin_fee_rate=TAKER, coin_fees_enabled=False)
    refused = order(rig, buy(rig))
    assert refused.status is OrderStatus.REJECTED
    assert refused.detail == "not sent: booking coin fees is switched off"
    assert rig.broker.submit_calls == 0
    assert rig.gate.released == ["r1"]
    assert rig.oms.submit(rig.entry("1", "100", key="s")).status is OrderStatus.ACCEPTED  # stock
    rig.broker.force_position("BTC/USD", D(1))
    exit_ = rig.oms.submit(rig.exit("1", str(PRICE), ref=COIN))
    assert "nothing left to sell" in exit_.detail  # our records hold none; never oversell


def test_with_the_switch_off_an_open_position_can_still_be_sold(coin: Rig) -> None:
    buy(coin)
    fill(coin)
    coin.oms._coin_fees_enabled = False
    assert coin.oms.submit(coin.exit(str(BOUGHT), str(PRICE), ref=COIN)).is_open


# ------------------------------------------------------------------ P&L


def test_the_fee_counts_once_in_the_profit(coin: Rig) -> None:
    start = coin.broker.account().equity
    buy(coin, D("0.5"))
    fill(coin)
    pnl = bot_pnl(coin.oms.orders(), "b1", lambda _r: PRICE)
    assert pnl == -D("0.00125") * PRICE  # exactly the fee
    assert pnl == coin.broker.account().equity - start
    (pos,) = open_positions(coin.oms.orders())
    assert pos.quantity == D("0.49875")
    assert pos.average_price == PRICE
    assert pos.uncovered == 0


# ------------------------------------------------------------------ matching, on its own


def _fills(*quantities: str) -> list[Fill]:
    return [
        Fill(f"f{i}", "o", D(q), D(1), D(0), T0 + timedelta(seconds=i))
        for i, q in enumerate(quantities)
    ]


def match(taken: str, *quantities: str) -> dict[str, Decimal] | None:
    return match_fees(_fills(*quantities), D(taken), ALPACA_CRYPTO_FEES)


def test_only_the_published_fees_are_accepted() -> None:
    assert match("0.0025", "1") == {"f0": D("0.0025")}
    assert match("0.0015", "1") == {"f0": D("0.0015")}
    off = ("0.002500001", "0.002499999", "0.0020", "0.001500001", "0.0000001", "0", "-0.0025")
    for taken in off:
        assert match(taken, "1") is None, taken
    assert match_fees([], D("0.0025"), ALPACA_CRYPTO_FEES) is None


def test_the_real_trade_allows_only_the_two_ways_to_round_its_fee() -> None:
    accepted = [n for n in range(1, 3000) if match(str(n * STEP), str(BOUGHT)) is not None]
    assert accepted == [587, 588, 979, 980]  # 0.15% = 587.98 and 0.25% = 979.97 units


def test_many_fills_are_booked_however_the_venue_rounds() -> None:
    parts = ["0.0322581"] * 31
    exact = D("0.0322581") * TAKER * 31
    for rounding in (ROUND_FLOOR, ROUND_HALF_EVEN, ROUND_CEILING):
        taken = 31 * (D("0.0322581") * TAKER).quantize(STEP, rounding)
        shares = match(str(taken), *parts)
        assert shares is not None
        assert sum(shares.values()) == taken
    assert match(str(exact.quantize(STEP, ROUND_CEILING)), *parts) is not None
    up = 31 * (D("0.0322581") * TAKER).quantize(STEP, ROUND_CEILING)
    assert match(str(up + STEP), *parts) is None


def test_an_order_that_starts_as_taker_and_rests_as_maker() -> None:
    fills = list(reversed(_fills("1", "2")))  # listed in any order: time decides
    assert match_fees(fills, D("0.0055"), ALPACA_CRYPTO_FEES) == {
        "f0": D("0.0025"),
        "f1": D("0.003"),
    }
    assert match_fees(fills, D("0.0065"), ALPACA_CRYPTO_FEES) is None  # maker first: impossible


def test_a_fee_that_would_eat_a_fill_is_refused() -> None:
    assert match("0.000000001", "0.000000001") is None


def test_a_fill_too_small_for_a_fee_of_its_own_is_fine() -> None:
    assert match("0.0025", "1", "0.0000001") == {"f0": D("0.0025"), "f1": D(0)}


def test_after_fee_counts_a_rounding_step_for_every_fill() -> None:
    assert after_fee(BOUGHT, 1, ALPACA_CRYPTO_FEES) == RECEIVED
    assert after_fee(D(1), 1, ALPACA_CRYPTO_FEES) == D("0.9975")
    assert after_fee(D(1), 3, ALPACA_CRYPTO_FEES) == D("0.997499998")
    assert after_fee(STEP, 5, ALPACA_CRYPTO_FEES) == 0


quantities = st.lists(
    st.integers(min_value=1_000, max_value=5_000_000_000).map(lambda n: n * STEP),
    min_size=1,
    max_size=6,
)
roundings = st.sampled_from([ROUND_FLOOR, ROUND_CEILING, ROUND_HALF_EVEN])


def _taken(parts: Sequence[Decimal], takers: int, rounding: str) -> Decimal:
    return sum(
        (
            (q * (TAKER if i < takers else MAKER)).quantize(STEP, rounding)
            for i, q in enumerate(parts)
        ),
        D(0),
    )


@settings(max_examples=400, deadline=None)
@given(parts=quantities, data=st.data(), rounding=roundings)
def test_every_real_fee_is_found_exactly(
    parts: list[Decimal], data: st.DataObject, rounding: str
) -> None:
    takers = data.draw(st.integers(0, len(parts)))
    fills = _fills(*[str(q) for q in parts])
    taken = _taken(parts, takers, rounding)
    shares = match_fees(fills, taken, ALPACA_CRYPTO_FEES)
    assert shares is not None
    assert sum(shares.values(), D(0)) == taken  # not one unit is lost or invented
    for f in fills:
        assert 0 <= shares[f.fill_id] < f.quantity


@settings(max_examples=600, deadline=None)
@given(parts=quantities, off=st.one_of(st.integers(-20, 20), st.integers(-(10**9), 10**9)))
def test_nothing_else_is_ever_booked(parts: list[Decimal], off: int) -> None:
    taken = _taken(parts, len(parts), ROUND_FLOOR) + off * STEP
    possible = set()
    for k in range(len(parts) + 1):
        possible |= {_taken(parts, k, r) for r in (ROUND_FLOOR, ROUND_HALF_EVEN, ROUND_CEILING)}
        exact = sum((q * (TAKER if i < k else MAKER) for i, q in enumerate(parts)), D(0))
        possible |= {exact.quantize(STEP, ROUND_FLOOR), exact.quantize(STEP, ROUND_CEILING)}
    shares = match_fees(_fills(*[str(q) for q in parts]), taken, ALPACA_CRYPTO_FEES)
    assert (shares is not None) == (taken in possible and taken > 0)


@settings(max_examples=400, deadline=None)
@given(parts=quantities, data=st.data())
def test_the_assumed_quantity_never_exceeds_what_was_received(
    parts: list[Decimal], data: st.DataObject
) -> None:
    takers = data.draw(st.integers(0, len(parts)))
    received = sum(parts, D(0)) - _taken(parts, takers, ROUND_CEILING)
    safe = after_fee(sum(parts, D(0)), len(parts), ALPACA_CRYPTO_FEES)
    assert 0 <= safe <= received


# ------------------------------------------------------------------ whole random trades

step = st.one_of(
    st.tuples(st.just("buy"), st.sampled_from(["b1", "b2"]), st.integers(20_000, 10**9)),
    st.tuples(st.just("sell"), st.sampled_from(["b1", "b2"])),
    st.tuples(st.just("price"), st.integers(-3, 3)),
    st.tuples(st.just("cap"), st.sampled_from([None, D("0.1"), D("0.000123457")])),
    st.tuples(st.just("hide"), st.booleans()),
    st.tuples(st.just("sync")),
)


class Market:
    """Two bots trading one coin on an account that charges its fee in the coin."""

    def __init__(self, rate: Decimal) -> None:
        self.rig = make_rig(cash=D(10**12), specs=FINE_SPECS, coin_fee_rate=rate)
        self.price = PRICE
        self.n = 0
        self.sold_blind = False  # something was sold, a fee is unknown and the coins are hidden

    def apply(self, kind: str, *args: Any) -> None:
        self.n += 1
        getattr(self, f"on_{kind}")(*args)

    def on_buy(self, bot: str, units: int) -> None:
        req = self.rig.entry(
            str(units * STEP), str(PRICE), ref=COIN, stop="50001.51", key=f"r{self.n}", bot=bot
        )
        with contextlib.suppress(DuplicateOrderError):
            self.rig.oms.submit(req)

    def on_sell(self, bot: str) -> None:
        for pos in open_positions(self.rig.oms.orders()):
            if pos.bot_id == bot:
                req = self.rig.exit(str(pos.quantity), "49000", ref=COIN, key=f"x{self.n}")
                self.rig.oms.submit(replace(req, bot_id=bot))

    def on_price(self, move: int) -> None:
        self.price = PRICE + 1000 * move
        self.rig.broker.set_price("BTC/USD", self.price)

    def on_cap(self, cap: Decimal | None) -> None:
        self.rig.broker.max_fill = cap

    def on_hide(self, hidden: bool) -> None:
        self.rig.broker.hidden_position = hidden

    def on_sync(self) -> None:
        self.rig.oms.sync()

    def check(self) -> None:
        for o in self.rig.oms.orders():
            assert 0 <= o.fee_quantity <= o.filled_quantity * TAKER + len(o.fill_ids) * STEP
            assert "insufficient" not in o.detail, "asked for more than the account has"
        assert all(q >= 0 for q in self.rig.broker._positions.values())
        self.sold_blind |= (
            self.rig.broker.hidden_position
            and any(
                o.filled for o in self.rig.broker._orders.values() if o.request.side is Side.SELL
            )
            and any(not o.fee_settled for o in self.rig.oms.orders() if o.request.side is Side.BUY)
        )

    def settle(self) -> None:
        self.rig.broker.hidden_position = False
        for o in self.rig.oms.orders():
            if o.is_open and o.request.role is OrderRole.ENTRY:
                self.rig.oms.cancel(o.client_order_id)
        self.rig.oms.sync()


@settings(max_examples=300, deadline=None)
@example(  # the stop, not an exit, sells while the account hides the coins
    events=[
        ("buy", "b1", 20_000),
        ("price", 0),
        ("hide", True),
        ("sync",),
        ("price", -2),
        ("price", 0),
        ("sync",),
    ],
    rate=MAKER,
)
@given(events=st.lists(step, max_size=25), rate=st.sampled_from([TAKER, MAKER]))
def test_random_trades_keep_our_records_equal_to_the_account(
    events: list[tuple[Any, ...]], rate: Decimal
) -> None:
    market = Market(rate)
    start = market.rig.broker.account().equity
    for event in events:
        market.apply(*event)
        market.check()
    market.settle()
    rig = market.rig
    if market.sold_blind and rig.oms.positions() != rig.broker.positions():
        assert reconciler(rig).run().halted  # wrong because the account was, but never silently
        return
    assert rig.oms.positions() == rig.broker.positions()  # to the last unit
    results = [bot_pnl(rig.oms.orders(), bot, lambda _r: market.price) for bot in ("b1", "b2")]
    assert sum((r for r in results if r is not None), D(0)) == (rig.broker.account().equity - start)
    assert not reconciler(rig).run().halted


def test_a_sold_position_does_not_hold_up_another_bots_stop(coin: Rig) -> None:
    coin.broker.reject_stops = True
    buy(coin, D(1))
    fill(coin)
    coin.oms.submit(coin.exit("1", str(PRICE), ref=COIN))
    fill(coin)
    assert coin.oms.positions() == {}
    coin.broker.reject_stops = False
    buy(coin, D(2), key="r2", bot="b2")
    fill(coin)
    working = [(o.request.bot_id, o.request.quantity) for o in stops(coin) if o.is_open]
    assert working == [("b2", D("1.995"))]


def test_a_second_buy_waits_until_the_first_fee_is_booked(coin: Rig) -> None:
    """With two unbooked fees nobody could tell who paid what."""
    coin.broker.max_fill = D("0.4")
    first = buy(coin, D(1))
    waiting = order(coin, buy(coin, D(1), key="r2", bot="b2"))  # the first hasn't filled
    assert waiting.status is OrderStatus.REJECTED
    assert waiting.detail == "not sent: another buy of BTC/USD isn't settled yet"
    assert coin.gate.released == ["r2"]
    fill(coin)
    assert order(coin, buy(coin, D(1), key="r3", bot="b2")).status is OrderStatus.REJECTED
    coin.broker.hidden_position = True
    fill(coin)
    fill(coin)
    assert order(coin, first).status is OrderStatus.FILLED
    assert order(coin, buy(coin, D(1), key="r4", bot="b2")).status is OrderStatus.REJECTED
    coin.broker.hidden_position = False
    coin.oms.sync()
    assert order(coin, buy(coin, D(1), key="r5", bot="b2")).is_open
    assert coin.oms.submit(coin.entry("1", "100", key="s")).is_open  # stocks never wait


def test_two_unbooked_buys_from_before_are_left_to_you(coin: Rig) -> None:
    """The engine can't create this any more; if it's found, nothing is guessed."""
    first = buy(coin, D(1))
    coin.broker.hidden_position = True
    fill(coin)
    second = replace(order(coin, first).request, client_order_id="old", bot_id="b2")
    coin.store.put(replace(order(coin, first), request=second, fill_ids=frozenset({"old-f"})))
    coin.broker._orders["old"] = coin.broker._orders[first]
    coin.broker.hidden_position = False
    coin.oms.sync()
    assert order(coin, first).fee_quantity == 0
    coin.clock.at += timedelta(minutes=2)
    coin.oms.sync()
    told = [p for k, p in coin.events.events if k == "coin_fee_unsettled"]
    assert [p["client_order_id"] for p in told] == [first, "old"]
    assert told[0]["detail"].startswith("2 buys share one fee; no bot can buy BTC/USD")


def test_an_exit_is_cut_down_to_whole_lots() -> None:
    rig = make_rig(coin_fee_rate=TAKER)  # lots of 0.0001
    buy(rig, D("0.3333"))
    fill(rig)
    assert rig.oms.positions() == {"BTC/USD": D("0.33246675")}
    sold = rig.oms.submit(rig.exit("0.3333", str(PRICE), ref=COIN))
    assert sold.request.quantity == D("0.3324")


# ------------------------------------------------------------------ found in review


def test_a_broker_error_while_booking_does_not_halt_entries(coin: Rig) -> None:
    cid = buy(coin, D(1))
    coin.broker.hidden_position = True
    fill(coin)
    coin.broker.hidden_position = False
    real = coin.broker._maybe_fail
    left = iter([None, BrokerUnavailableError("429")])  # the account can be read, an order not

    def flaky() -> None:
        failure = next(left, None)
        if failure is not None:
            raise failure
        real()

    coin.broker._maybe_fail = flaky  # type: ignore[method-assign]
    report = reconciler(coin).run()
    coin.broker._maybe_fail = real  # type: ignore[method-assign]
    assert not report.halted
    assert "BTC/USD: the fee of a buy can't be booked yet" in report.notes
    assert not reconciler(coin).run().halted
    assert order(coin, cid).fee_quantity == TAKER


def test_an_account_that_cant_be_read_still_halts(coin: Rig) -> None:
    buy(coin, D(1))
    fill(coin)
    coin.broker.fail_next.append(BrokerUnavailableError("429"))
    report = reconciler(coin).run()
    assert report.halted  # spec 008: we can't tell what we hold
    assert report.notes == ("broker unreadable: 429",)


def test_a_remainder_too_small_to_trade_is_never_sent_to_the_broker() -> None:
    specs = {COIN: replace(FINE_SPECS[COIN], min_qty=D("0.002"))}
    rig = make_rig(cash=D(10_000_000), specs=specs, coin_fee_rate=TAKER)
    buy(rig, D("0.002"))  # after the fee less than the minimum is left
    fill(rig)
    calls, errors = rig.broker.submit_calls, rig.gate.errors
    refused = rig.oms.submit(rig.exit("0.002", str(PRICE), ref=COIN))
    assert refused.detail == "not sent: nothing left to sell"
    assert (rig.broker.submit_calls, rig.gate.errors) == (calls, errors)


def test_a_new_position_forgets_the_stop_of_a_sold_one() -> None:
    spec = {COIN: replace(FINE_SPECS[COIN], min_qty=D("0.002"))}
    rig = make_rig(cash=D(10_000_000), specs=spec, coin_fee_rate=MAKER)
    buy(rig, D(1))
    rig.broker.hidden_position = True
    fill(rig)
    rig.oms.submit(rig.exit("1", str(PRICE), ref=COIN))
    rig.broker.set_price("BTC/USD", PRICE)
    rig.broker.hidden_position = False
    rig.oms.sync()
    assert open_positions(rig.oms.orders(), specs=spec) == []  # 0.001 can't be traded
    rig.oms.submit(rig.entry("2", "40000", ref=COIN, stop="39000", key="r2"))
    rig.broker.set_price("BTC/USD", D(40000))
    rig.oms.sync()
    (pos,) = open_positions(rig.oms.orders(), specs=spec)
    assert (pos.stop, pos.average_price) == (D(39000), D(40000))
    assert pos.quantity == D("1.998")  # the remainder is still counted and is sold with the rest


def test_syncing_does_not_get_slower_with_every_trade(coin: Rig) -> None:
    for n in range(12):
        buy(coin, D(1), key=f"r{n}")
        fill(coin)
        coin.oms.submit(coin.exit("1", str(PRICE), ref=COIN, key=f"x{n}"))
        fill(coin)
    lookups: list[str] = []
    real = coin.store.get

    def counted(client_order_id: str) -> Order | None:
        lookups.append(client_order_id)
        return real(client_order_id)

    coin.store.get = counted  # type: ignore[method-assign]
    coin.clock.at += timedelta(minutes=10)  # the fills are no longer re-read
    coin.oms.sync()
    coin.clock.at += timedelta(minutes=10)
    lookups.clear()
    coin.oms.sync()
    assert lookups == []
