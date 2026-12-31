"""Regression tests for the second review of spec 020 (coin fees)."""

from collections.abc import Mapping
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from tradex_core.market import InstrumentRef
from tradex_execution.broker import BrokerError, OrderRejectedError
from tradex_execution.loss_guard import InMemoryLossStore, LossGuard
from tradex_execution.model import BrokerOrder, Order, OrderRequest, OrderRole, OrderStatus
from tradex_execution.reconcile import Reconciler
from tradex_execution.testing import COIN, FINE_SPECS, STOCK, FakeGate, Rig, make_rig
from tradex_risk.bots import Bot
from tradex_risk.limits import LossLimits

D = Decimal
TAKER, MAKER = D("0.0025"), D("0.0015")
PRICE = D(50000)


@pytest.fixture
def coin() -> Rig:
    return make_rig(cash=D(10_000_000), specs=FINE_SPECS, coin_fee_rate=TAKER)


def buy(rig: Rig, qty: str, *, key: str = "r1", bot: str = "b1", stop: str | None = "49000") -> str:
    request = rig.entry(qty, str(PRICE), ref=COIN, stop=stop, key=key, bot=bot)
    rig.oms.submit(request)
    return request.client_order_id


def fill(rig: Rig, price: Decimal = PRICE) -> None:
    rig.broker.set_price("BTC/USD", price)
    rig.oms.sync()


def order(rig: Rig, cid: str) -> Order:
    found = rig.store.get(cid)
    assert found is not None
    return found


def reconciler(rig: Rig) -> Reconciler:
    steps = {ref.symbol: spec.lot_step for ref, spec in FINE_SPECS.items()}
    return Reconciler(rig.oms, rig.broker, rig.gate, rig.clock, rig.events, lot_steps=steps)


# ------------------------------------------------------------------ 1. a sell the broker refuses


class LossGateStub(FakeGate):
    def set_loss_block(self, bot_id: str, detail: str | None) -> None: ...


def refuse_sells(rig: Rig) -> None:
    real = rig.broker.submit

    def submit(request: OrderRequest) -> BrokerOrder:
        if request.role is OrderRole.EXIT:
            rig.broker.submit_calls += 1
            raise OrderRejectedError("cost basis must be >= minimal amount of order 10")
        return real(request)

    rig.broker.submit = submit  # type: ignore[method-assign]


def guard(rig: Rig, last: Decimal, ref: InstrumentRef = COIN) -> tuple[LossGuard, Bot]:
    bot = Bot("b1", "s", frozenset({ref.asset_class}), D(100_000), 5, limits=LossLimits())
    watch = LossGuard(
        rig.oms,
        LossGateStub(),
        InMemoryLossStore(),
        rig.clock,
        rig.events,
        specs=FINE_SPECS,
        price=lambda _: last,
        reject_proposals=lambda *_: None,
    )
    return watch, bot


def bare(rig: Rig, qty: str) -> None:
    """A holding whose stop was refused."""
    rig.broker.reject_stops = True
    buy(rig, qty)
    fill(rig)


def test_a_small_sell_the_broker_refuses_is_not_repeated_every_minute(coin: Rig) -> None:
    bare(coin, "0.0001")  # $5
    refuse_sells(coin)
    watch, bot = guard(coin, D(48000))
    calls, errors = coin.broker.submit_calls, coin.gate.errors
    rows = len(coin.oms.orders())
    for _ in range(60):
        watch.check([bot])
        coin.clock.at += timedelta(minutes=1)
    assert coin.broker.submit_calls == calls + 1
    assert coin.gate.errors == errors  # it can't trip the error breaker
    assert len(coin.oms.orders()) == rows + 1
    assert coin.events.kinds().count("stop_breached") == 1
    watch.check([bot])  # an hour later it's tried again
    assert coin.broker.submit_calls == calls + 2


def test_a_sell_that_is_worth_more_is_repeated_and_counts_as_an_error(coin: Rig) -> None:
    bare(coin, "0.01")  # $500
    refuse_sells(coin)
    watch, bot = guard(coin, D(48000))
    calls, errors = coin.broker.submit_calls, coin.gate.errors
    for _ in range(3):
        watch.check([bot])
        coin.clock.at += timedelta(minutes=1)
    assert coin.broker.submit_calls == calls + 3
    assert coin.gate.errors == errors + 3


def small_exit(rig: Rig, qty: str, limit: str = "50000", key: str = "x1") -> Order:
    return rig.oms.submit(rig.exit(qty, limit, ref=COIN, key=key))


def test_a_refused_small_sell_keeps_the_stop_that_is_working(coin: Rig) -> None:
    buy(coin, "0.001")
    fill(coin)
    refuse_sells(coin)
    assert small_exit(coin, "0.0001").detail.startswith("broker rejected")
    coin.oms.sync()
    working = [o for o in coin.oms.orders() if o.is_open]
    cancels: list[str] = []
    coin.broker.cancel = cancels.append  # type: ignore[assignment,method-assign]
    again = small_exit(coin, "0.0001", key="x2")
    assert again.detail == "not sent: the broker refused to sell so little in the last hour"
    assert cancels == []
    assert [o for o in coin.oms.orders() if o.is_open] == working


@pytest.mark.parametrize(
    ("qty", "limit", "sent"),
    [
        ("0.0001", "50000", False),
        ("0.00009", "50000", False),  # even less
        ("0.000100001", "50000", True),  # more than was refused
        ("0.0001", "100000", True),  # now worth $10
        ("0.0001", "99999.99", False),
    ],
)
def test_only_what_is_sure_to_be_refused_again_is_held_back(
    coin: Rig, qty: str, limit: str, sent: bool
) -> None:
    bare(coin, "0.001")
    refuse_sells(coin)
    small_exit(coin, "0.0001")
    calls = coin.broker.submit_calls
    small_exit(coin, qty, limit, key="x2")
    assert coin.broker.submit_calls == calls + sent


def test_a_sell_we_did_not_send_ourselves_or_of_a_share_is_tried_again(coin: Rig) -> None:
    bare(coin, "0.001")
    first = small_exit(coin, "0.0001")
    coin.store.put(replace(first, status=OrderStatus.REJECTED, detail="not sent: rate limit"))
    assert small_exit(coin, "0.0001", key="x2").is_open

    shares = make_rig(specs=FINE_SPECS)
    shares.oms.submit(shares.entry("2", "4", ref=STOCK, stop=None))
    shares.broker.set_price("AAPL", D(4))
    shares.oms.sync()
    refuse_sells(shares)
    for key in ("x1", "x2"):  # a $4 share is an ordinary order
        shares.oms.submit(shares.exit("1", "4", key=key))
    assert shares.gate.errors == 2
    assert shares.broker.submit_calls == 3


def test_another_bot_or_coin_is_not_held_back(coin: Rig) -> None:
    bare(coin, "0.001")
    buy(coin, "0.001", key="r2", bot="b2")
    fill(coin)
    refuse_sells(coin)
    small_exit(coin, "0.0001")
    calls = coin.broker.submit_calls
    other = replace(coin.exit("0.0001", "50000", ref=COIN, key="x2"), bot_id="b2")
    coin.oms.submit(other)
    assert coin.broker.submit_calls == calls + 1


def test_a_stop_is_still_sent_after_a_refused_small_sell(coin: Rig) -> None:
    bare(coin, "0.0001")
    refuse_sells(coin)
    small_exit(coin, "0.0001")
    coin.broker.reject_stops = False
    stop = replace(coin.exit("0.0001", "48500", ref=COIN, key="s"), role=OrderRole.STOP)
    assert coin.oms.submit(stop).is_open


def test_a_refused_small_stop_is_not_an_error_but_a_refused_buy_is(coin: Rig) -> None:
    errors = coin.gate.errors
    bare(coin, "0.0001")
    assert coin.gate.errors == errors
    coin.broker.reject_symbols.add("BTC/USD")
    buy(coin, "0.0001", key="r2")
    assert coin.gate.errors == errors + 1


# ------------------------------------------------------------------ 2. a fee of nothing


def test_a_buy_too_small_for_a_fee_does_not_block_the_coin(coin: Rig) -> None:
    coin.broker.max_fill = D("0.0000001")  # 0.25% of it is less than the smallest unit
    cid = buy(coin, "0.01")
    coin.broker.set_price("BTC/USD", PRICE)
    coin.broker.cancel(cid)
    coin.broker.force_position("BTC/USD", D("0.0000001"))  # the venue rounded the fee down
    coin.oms.sync()
    settled = order(coin, cid)
    assert settled.fee_quantity == 0
    assert settled.fee_settled
    assert coin.oms.received(settled) == D("0.0000001")
    assert order(coin, buy(coin, "0.01", key="r2")).is_open


def test_no_fee_on_a_buy_that_should_have_one_is_reported_once(coin: Rig) -> None:
    """The books match, so reconciliation has nothing to say, but the coin can't be bought."""
    cid = buy(coin, "1")
    coin.broker.set_price("BTC/USD", PRICE)
    coin.broker.force_position("BTC/USD", D(1))
    coin.oms.sync()
    assert not order(coin, cid).fee_settled
    assert "coin_fee_unsettled" not in coin.events.kinds()  # the account may be late
    for _ in range(3):
        coin.clock.at += timedelta(minutes=2)
        coin.oms.sync()
    told = [p for k, p in coin.events.events if k == "coin_fee_unsettled"]
    assert told == [
        {
            "client_order_id": cid,
            "bot_id": "b1",
            "symbol": "BTC/USD",
            "detail": "the account shows a fee of 0, not the published one; "
            "no bot can buy BTC/USD until this is settled",
        }
    ]
    assert order(coin, buy(coin, "1", key="r2")).status is OrderStatus.REJECTED


# ------------------------------------------------------------------ 3. what's left has no stop


def unprotected(rig: Rig) -> list[str]:
    return [p["detail"] for k, p in rig.events.events if k == "unprotected"]


def test_what_a_partial_sale_leaves_without_a_stop_is_reported(coin: Rig) -> None:
    buy(coin, "1")
    fill(coin)
    coin.broker.max_fill = D("0.4")
    sale = coin.oms.submit(coin.exit("1", str(PRICE), ref=COIN))
    fill(coin)
    assert unprotected(coin) == []  # the sale is still working
    coin.broker.expire(sale.client_order_id)
    coin.oms.sync()
    assert unprotected(coin) == ["0.5975 BTC/USD has no working stop"]
    coin.oms.sync()
    assert len(unprotected(coin)) == 2  # on every sync until it has one


def test_a_stop_that_was_cancelled_is_reported(coin: Rig) -> None:
    buy(coin, "1")
    fill(coin)
    (stop,) = [o for o in coin.oms.orders() if o.request.role is OrderRole.STOP]
    coin.broker.cancel(stop.client_order_id)
    coin.oms.sync()
    assert unprotected(coin) == ["0.9975 BTC/USD has no working stop"]


def test_selling_a_position_reports_and_places_no_stop_meanwhile(coin: Rig) -> None:
    buy(coin, "1")
    fill(coin)
    coin.oms.submit(coin.exit("1", str(PRICE), ref=COIN))
    assert unprotected(coin) == []


def test_the_fee_itself_may_be_left_without_a_stop(coin: Rig) -> None:
    coin.broker.coin_fee_rate = MAKER
    buy(coin, "1")
    coin.broker.hidden_position = True
    fill(coin)
    coin.broker.hidden_position = False
    coin.oms.sync()  # 0.9985 received, 0.9975 has a stop
    assert coin.oms.positions() == {"BTC/USD": D("0.9985")}
    assert unprotected(coin) == []


# ------------------------------------------------------------------ 4. the stop comes first


def test_a_failure_while_booking_the_fee_never_stops_the_stop(
    coin: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> dict[str, Decimal]:
        raise ValueError("not JSON")

    monkeypatch.setattr(coin.broker, "positions", broken)
    buy(coin, "1")
    errors = coin.gate.errors
    fill(coin)
    (stop,) = [o for o in coin.oms.orders() if o.request.role is OrderRole.STOP]
    assert (stop.is_open, stop.request.quantity) == (True, D("0.9975"))
    assert coin.gate.errors == errors + 1
    assert ("coin_fee_failed", {"detail": "ValueError: not JSON"}) in coin.events.events


def test_an_unreadable_reply_to_an_order_is_looked_up_not_lost(coin: Rig) -> None:
    real = coin.broker.submit
    seen: list[str] = []

    def submit(request: OrderRequest) -> BrokerOrder:
        real(request)
        seen.append(request.client_order_id)
        raise BrokerError("unknown order status")

    coin.broker.submit = submit  # type: ignore[method-assign]
    assert order(coin, buy(coin, "1")).status is OrderStatus.ACCEPTED
    assert len(seen) == 1  # never sent twice


# ------------------------------------------------------------------ 5. the account catches up


def test_an_account_that_catches_up_during_the_check_does_not_halt(coin: Rig) -> None:
    cid = buy(coin, "1")
    coin.broker.hidden_position = True
    fill(coin)
    real, reads = coin.broker.positions, 0

    def positions() -> dict[str, Decimal]:
        nonlocal reads
        reads += 1
        coin.broker.hidden_position = reads == 1
        return real()

    coin.broker.positions = positions  # type: ignore[method-assign]
    report = reconciler(coin).run()
    assert not report.halted
    assert report.mismatches == ()
    assert order(coin, cid).fee_quantity == TAKER
    assert reads == 2
    reads = 5
    assert not reconciler(coin).run().halted
    assert reads == 6  # one read when all is well


def test_the_fee_and_the_comparison_use_the_same_reading(coin: Rig) -> None:
    buy(coin, "1")
    coin.broker.hidden_position = True
    fill(coin)
    given: list[Mapping[str, Decimal] | None] = []
    real = coin.oms.settle_fees

    def settle(there: Mapping[str, Decimal] | None = None) -> dict[str, Decimal]:
        given.append(there)
        return real(there)

    coin.oms.settle_fees = settle  # type: ignore[method-assign]
    assert reconciler(coin).run().halted  # nothing after two readings
    assert given == [{}, {}]
    assert len(coin.gate.halts) == 1


# ------------------------------------------------------------------ rules mutation testing found
# not pinned down


def test_an_exit_is_capped_to_all_of_this_bots_buys_and_nobody_elses(coin: Rig) -> None:
    coin.broker.reject_stops = True  # so nothing but the cap itself limits the exit
    buy(coin, "0.4")
    fill(coin)
    buy(coin, "0.6", key="r2")
    fill(coin)
    buy(coin, "2", key="r3", bot="b2")
    fill(coin)
    sold = coin.oms.submit(coin.exit("3", str(PRICE), ref=COIN))
    assert sold.request.quantity == D("0.9975")  # 0.4 and 0.6, less their fees


def test_a_bots_exit_does_not_count_its_other_instruments(coin: Rig) -> None:
    coin.oms.submit(coin.entry("10", "100", ref=STOCK, stop=None, key="s"))
    coin.broker.set_price("AAPL", D(100))
    bare(coin, "1")
    sold = coin.oms.submit(coin.exit("5", str(PRICE), ref=COIN))
    assert sold.request.quantity == D("0.9975")


def test_cash_is_compared_from_where_the_engine_started(coin: Rig) -> None:
    """After a restart earlier trades are already in the account's cash."""
    buy(coin, "1")
    fill(coin)
    check = reconciler(coin)
    assert check.run().transfer is None
    second = check.run()
    assert (second.cash_difference, second.transfer) == (D(0), None)
    coin.oms.submit(coin.exit("1", str(PRICE), ref=COIN))
    fill(coin)
    third = check.run()
    assert (third.cash_difference, third.transfer) == (D(0), None)


@pytest.mark.parametrize(("amount", "found"), [("1", None), ("1.01", "1.01"), ("-1.01", "-1.01")])
def test_only_more_than_a_dollar_is_a_transfer(coin: Rig, amount: str, found: str | None) -> None:
    check = reconciler(coin)
    check.run()
    coin.broker.deposit(D(amount))
    assert check.run().transfer == (None if found is None else D(found))
    assert check.run().transfer is None  # booked once


def test_a_remainder_with_no_stop_is_not_reported_if_nobody_can_sell_it() -> None:
    specs = {COIN: replace(FINE_SPECS[COIN], min_qty=D("0.02"))}
    rig = make_rig(cash=D(10_000_000), specs=specs, coin_fee_rate=TAKER)
    buy(rig, "1")
    fill(rig)
    rig.broker.max_fill = D("0.98")
    sale = rig.oms.submit(rig.exit("1", str(PRICE), ref=COIN))
    fill(rig)
    rig.broker.expire(sale.client_order_id)
    rig.oms.sync()
    assert rig.oms.positions() == {"BTC/USD": D("0.0175")}
    assert unprotected(rig) == []


def test_with_the_switch_off_no_fee_is_booked(coin: Rig) -> None:
    cid = buy(coin, "1")
    coin.oms._coin_fees_enabled = False
    fill(coin)
    assert not order(coin, cid).fee_settled
    assert order(coin, cid).fee_quantity == 0


def test_selling_one_position_does_not_delay_the_stop_of_another(coin: Rig) -> None:
    buy(coin, "1")
    fill(coin)
    buy(coin, "2", key="r2", bot="b2")
    coin.broker.set_price("BTC/USD", PRICE)  # filled, not synced: b2 has no stop yet
    coin.oms.submit(coin.exit("1", str(PRICE), ref=COIN))  # this syncs on its way
    working = [
        (o.request.bot_id, o.request.quantity)
        for o in coin.oms.orders()
        if o.is_open and o.request.role is OrderRole.STOP
    ]
    assert working == [("b2", D("1.995"))]


def test_a_second_transfer_right_after_the_first_is_found_too(coin: Rig) -> None:
    check = reconciler(coin)
    check.run()
    for amount in (D(500), D(-200)):
        coin.broker.deposit(amount)
        assert check.run().transfer == amount


def two_unsettled_buys(rig: Rig) -> list[str]:
    """Can't happen any more; stored by an older version."""
    first = buy(rig, "1")
    rig.broker.hidden_position = True
    fill(rig)
    second = replace(order(rig, first).request, client_order_id="old", bot_id="b2")
    rig.store.put(replace(order(rig, first), request=second, fill_ids=frozenset({"old-f"})))
    rig.broker._orders["old"] = rig.broker._orders[first]
    rig.broker.hidden_position = False
    return [first, "old"]


def test_a_difference_is_never_given_to_one_of_two_buys(coin: Rig) -> None:
    ids = two_unsettled_buys(coin)
    coin.broker.force_position("BTC/USD", 2 - TAKER)  # exactly the fee of either one
    coin.oms.sync()
    assert [order(coin, i).fee_settled for i in ids] == [False, False]


def test_a_buy_already_reported_does_not_hide_the_next(coin: Rig) -> None:
    ids = two_unsettled_buys(coin)
    coin.oms._told.add(ids[0])
    coin.clock.at += timedelta(minutes=2)
    coin.oms.sync()
    told = [p["client_order_id"] for k, p in coin.events.events if k == "coin_fee_unsettled"]
    assert told == ["old"]


def test_a_fee_that_is_booked_late_is_not_reported_as_unsettled(coin: Rig) -> None:
    cid = buy(coin, "1")
    coin.broker.hidden_position = True
    fill(coin)
    coin.clock.at += timedelta(minutes=5)
    coin.broker.hidden_position = False
    coin.oms.sync()
    assert order(coin, cid).fee_settled
    assert "coin_fee_unsettled" not in coin.events.kinds()


def test_a_single_share_without_a_stop_is_reported() -> None:
    rig = make_rig()
    rig.oms.submit(rig.entry("1", "100"))
    rig.broker.set_price("AAPL", D(100))
    rig.oms.sync()
    (stop,) = [o for o in rig.oms.orders() if o.request.role is OrderRole.STOP]
    rig.broker.cancel(stop.client_order_id)
    rig.oms.sync()
    assert unprotected(rig) == ["1 AAPL has no working stop"]
