"""``LossGuard`` (spec 015): a bot that hits a limit is flattened and blocked; a position is never
left below its stop or without one."""

from dataclasses import dataclass, field, replace
from datetime import timedelta
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tradex_core.market import InstrumentRef, InstrumentSpec
from tradex_execution.loss_guard import UNKNOWN, InMemoryLossStore, LossGuard
from tradex_execution.model import Order, OrderRole, OrderStatus, OrderType
from tradex_execution.positions import bot_pnl, open_positions
from tradex_execution.testing import COIN, FINE_SPECS, SPECS, STOCK, Rig, make_rig
from tradex_risk.bots import Bot
from tradex_risk.limits import LossLimits

D = Decimal


@dataclass
class Guarded:
    rig: Rig
    specs: dict = field(default_factory=lambda: dict(SPECS))  # type: ignore[type-arg]
    prices: dict[InstrumentRef, Decimal | None] = field(
        default_factory=lambda: {STOCK: D(100), COIN: D(100)}
    )
    blocks: dict[str, str | None] = field(default_factory=dict)
    rejected: list[tuple[str, str]] = field(default_factory=list)
    store: InMemoryLossStore = field(default_factory=InMemoryLossStore)
    limits: LossLimits | None = field(default_factory=LossLimits)
    allocation: Decimal = Decimal("10000")

    def __post_init__(self) -> None:
        self.restart()

    def restart(self) -> None:
        self.guard = LossGuard(
            self.rig.oms,
            self,
            self.store,
            self.rig.clock,
            self.rig.events,
            specs=self.specs,
            price=lambda r: self.prices[r],
            reject_proposals=lambda b, why: self.rejected.append((b, why)),
        )

    def set_loss_block(self, bot_id: str, detail: str | None) -> None:
        self.blocks[bot_id] = detail

    def bot(self, bot_id: str = "b1") -> Bot:
        classes = frozenset({STOCK.asset_class, COIN.asset_class})
        return Bot(bot_id, "s", classes, self.allocation, 5, limits=self.limits)

    def tick(self, price: str | None = None, *, trade: bool = True) -> None:
        """One minute: the market moves, orders sync, the guard checks."""
        self.rig.clock.at += timedelta(minutes=1)
        if price is not None:
            self.prices = {STOCK: D(price), COIN: D(price)}
            if trade:
                self.rig.broker.set_price("AAPL", D(price))
                self.rig.broker.set_price("BTC/USD", D(price))
        self.rig.oms.sync()
        self.guard.check([self.bot()])

    def buy(self, *, ref: InstrumentRef = STOCK, qty: str = "50", stop: str | None = "99") -> None:
        self.rig.oms.submit(self.rig.entry(qty=qty, ref=ref, stop=stop))
        self.tick("100")

    def open(self, role: OrderRole) -> list[Order]:
        return [o for o in self.rig.store.open_orders() if o.request.role is role]

    def events(self, kind: str) -> list[dict]:  # type: ignore[type-arg]
        return [p for k, p in self.rig.events.events if k == kind]


@pytest.fixture
def g() -> Guarded:
    return Guarded(make_rig())


def test_a_healthy_bot_is_allowed_to_trade(g: Guarded) -> None:
    g.buy()
    g.tick("100.5")
    assert g.blocks == {"b1": None}
    assert g.rejected == []
    assert len(g.open(OrderRole.STOP)) == 1
    state = g.guard.state("b1")
    assert state is not None
    assert state.last_pnl == 25


def test_a_bot_without_limits_is_left_alone(g: Guarded) -> None:
    g.limits = None
    g.buy()
    assert g.blocks == {}
    assert g.guard.state("b1") is None


def test_the_daily_limit_flattens_and_blocks_until_tomorrow(g: Guarded) -> None:
    g.buy(stop="90")
    g.tick("96")  # 50 x $4 = $200 = 2%
    assert g.blocks["b1"] == "daily loss limit reached: it trades again tomorrow (UTC)"
    assert g.rejected == [("b1", g.blocks["b1"])]
    assert g.events("bot_loss_limit") == [
        {
            "bot_id": "b1",
            "detail": g.blocks["b1"],
            "lost_today": "200.00",
            "lost_from_peak": "200.00",
            "allocation": "10000",
        }
    ]
    assert g.open(OrderRole.STOP) == []
    assert len(g.open(OrderRole.EXIT)) == 1
    g.tick("96")
    assert g.rig.broker.positions() == {}
    assert len(g.events("bot_loss_limit")) == 1  # reported once
    g.rig.clock.at += timedelta(days=1)
    g.tick()
    assert g.blocks["b1"] is None


def test_the_maximum_loss_halts_across_restarts_until_resumed(g: Guarded) -> None:
    g.limits = LossLimits(daily_loss=D("0.05"), max_loss=D("0.03"))
    g.buy(stop="90")
    g.tick("94")
    g.tick("94")
    assert g.rig.broker.positions() == {}
    g.rig.clock.at += timedelta(days=3)
    g.restart()
    g.tick()
    assert g.blocks == {"b1": "maximum loss reached: resume the bot with a reason"}
    g.guard.resume("b1")
    g.tick()
    assert g.blocks == {"b1": None}
    g.guard.forget("b1")
    assert g.guard.state("b1") is None
    g.guard.resume("b1")  # nothing to resume
    assert g.guard.state("b1") is None


def test_a_tripped_bots_working_entry_is_cancelled(g: Guarded) -> None:
    g.buy(stop="90")
    waiting = g.rig.oms.submit(g.rig.entry(qty="1", limit="10", ref=COIN, stop="9", key="r2"))
    other = g.rig.oms.submit(g.rig.entry(qty="1", limit="10", stop="9", key="r3", bot="b2"))
    g.tick("96")
    assert g.rig.store.get(waiting.client_order_id).status is OrderStatus.CANCELED  # type: ignore[union-attr]
    assert g.rig.store.get(other.client_order_id).is_open  # type: ignore[union-attr]


def test_a_missing_price_blocks_entries_and_touches_nothing(g: Guarded) -> None:
    g.buy()
    g.prices = {STOCK: None}
    g.tick()
    assert g.blocks["b1"] == UNKNOWN
    assert len(g.open(OrderRole.STOP)) == 1
    assert g.events("loss_guard_failed") == []


def test_a_tripped_bot_without_a_price_keeps_its_stop_and_says_so_once(g: Guarded) -> None:
    g.buy(stop="90")
    g.rig.broker.reject_symbols.add("AAPL")  # the exit is refused
    g.tick("96")
    assert "not tradable" in g.events("loss_guard_failed")[0]["detail"]
    g.prices = {STOCK: None}
    g.tick()
    g.tick()
    assert g.blocks["b1"] is not None
    assert [e["detail"] for e in g.events("loss_guard_failed")][1:] == ["no price"]


@pytest.mark.parametrize("ref", [STOCK, COIN])
def test_a_position_below_its_stop_twice_is_sold(g: Guarded, ref: InstrumentRef) -> None:
    g.buy(ref=ref, qty="10")
    g.tick("97", trade=False)  # gapped through the stop without filling it
    assert g.open(OrderRole.EXIT) == []
    g.tick("97", trade=False)
    assert g.events("stop_breached") == [
        {
            "bot_id": "b1",
            "symbol": ref.symbol,
            "stop": "99",
            "price": "97",
            "quantity": "10",
        }
    ]
    assert g.open(OrderRole.STOP) == []
    assert len(g.open(OrderRole.EXIT)) == 1
    g.rig.broker.set_price(ref.symbol, D(97))
    g.tick()
    assert g.rig.broker.positions() == {}


def test_one_dip_below_the_stop_is_forgiven(g: Guarded) -> None:
    g.buy(qty="10")
    for price in ("98.5", "99", "98.5", "99.5"):  # at the stop isn't below it
        g.tick(price, trade=False)
    assert g.events("stop_breached") == []


def test_an_exit_follows_a_falling_price_but_is_left_alone_otherwise(g: Guarded) -> None:
    g.buy(qty="10")
    g.tick("97", trade=False)
    g.tick("97", trade=False)
    (first,) = g.open(OrderRole.EXIT)
    g.tick("97", trade=False)
    assert g.open(OrderRole.EXIT) == [first]  # still marketable: keep its place
    g.tick("90", trade=False)
    (second,) = g.open(OrderRole.EXIT)
    assert second.request.limit_price < 90 < first.request.limit_price


def test_a_lapsed_stop_is_replaced_at_the_same_level(g: Guarded) -> None:
    g.buy(qty="10")
    (leg,) = g.open(OrderRole.STOP)
    g.rig.broker.expire(leg.client_order_id)  # a day stop at the close
    g.tick("101")
    assert g.open(OrderRole.STOP) == []
    g.tick("101")
    (again,) = g.open(OrderRole.STOP)
    assert again.request.stop_price == 99
    assert again.request.quantity == 10
    g.tick("101")
    assert len(g.open(OrderRole.STOP)) == 1
    g.rig.broker.expire(again.client_order_id)  # and again the next time
    g.tick("101")
    g.tick("101")
    assert len(g.open(OrderRole.STOP)) == 1


def test_a_position_without_any_stop_gets_the_bots_own(g: Guarded) -> None:
    g.buy(qty="10", stop=None)
    g.tick("100")
    (stop,) = g.open(OrderRole.STOP)
    assert stop.request.stop_price == 99  # 1% below what it paid


def test_a_refused_replacement_is_reported_and_not_sent_every_minute(g: Guarded) -> None:
    g.buy(qty="10")
    g.rig.broker.expire(g.open(OrderRole.STOP)[0].client_order_id)
    g.rig.broker.reject_symbols.add("AAPL")
    calls = g.rig.broker.submit_calls
    for _ in range(5):
        g.tick("101")
    assert g.rig.broker.submit_calls == calls + 1
    assert len(g.events("loss_guard_failed")) == 1
    g.rig.broker.reject_symbols.clear()
    g.rig.clock.at += timedelta(days=1)
    g.tick("101")
    assert len(g.open(OrderRole.STOP)) == 1  # tried again the next day


def test_unknown_trading_rules_are_reported(g: Guarded) -> None:
    g.buy(qty="10")
    g.rig.broker.expire(g.open(OrderRole.STOP)[0].client_order_id)
    g.specs.clear()
    g.tick("101")
    g.tick("101")
    assert [e["detail"] for e in g.events("loss_guard_failed")] == ["no trading rules"]
    g.tick("80", trade=False)
    assert [e["detail"] for e in g.events("loss_guard_failed")] == ["no trading rules"]


def test_an_entry_that_is_still_filling_waits_for_its_own_stop(g: Guarded) -> None:
    g.rig.broker.max_fill = D(4)
    g.buy(qty="10")
    g.tick(trade=False)
    g.tick(trade=False)
    assert g.open(OrderRole.STOP) == []
    assert g.rig.oms.positions() == {"AAPL": D(4)}
    g.tick("95", trade=False)
    g.tick("95", trade=False)  # below the stop: stop buying and sell what filled
    assert g.open(OrderRole.ENTRY) == []
    assert g.open(OrderRole.EXIT)[0].request.quantity == 4


# ------------------------------------------------------------------ positions and P&L


def test_positions_restart_from_flat_and_pnl_counts_everything(g: Guarded) -> None:
    g.rig.broker.fee_rate = D("0.001")
    g.buy(qty="10", stop="99")
    g.rig.oms.submit(g.rig.exit("10", limit="110"))
    g.tick("110")
    assert open_positions(g.rig.oms.orders()) == []
    g.rig.clock.at += timedelta(minutes=1)
    g.rig.oms.submit(g.rig.entry(qty="5", limit="80", stop="70", key="r2"))
    g.tick("80")
    (pos,) = open_positions(g.rig.oms.orders())
    assert [pos.quantity, pos.average_price, pos.stop, pos.uncovered] == [5, 80, 70, 0]
    # bought 1000, sold 1100, fees 1 + 1.10, then 5 @ 80 (fee 0.40) now at 85
    orders = g.rig.oms.orders()
    assert bot_pnl(orders, "b1", lambda _r: D(85)) == D(100) - D("2.50") + 25
    assert bot_pnl(orders, "b1", lambda _r: None) is None
    assert bot_pnl(orders, "b2", lambda _r: None) == 0


def test_adding_to_a_position_keeps_the_higher_stop(g: Guarded) -> None:
    g.buy(ref=COIN, qty="10", stop="99")
    g.rig.oms.submit(g.rig.entry(ref=COIN, qty="10", stop="95", key="r2"))
    g.tick("100")
    (pos,) = open_positions(g.rig.oms.orders())
    assert [pos.quantity, pos.stop, pos.bot_id] == [20, 99, "b1"]


@settings(max_examples=60, deadline=None)
@given(
    ref=st.sampled_from([STOCK, COIN]),
    moves=st.lists(
        st.tuples(st.integers(80, 110), st.booleans(), st.booleans()), min_size=1, max_size=15
    ),
)
def test_a_guarded_position_is_always_protected_and_never_oversold(
    ref: InstrumentRef, moves: list[tuple[int, bool, bool]]
) -> None:
    """Whatever the price does and whichever orders lapse: never short, never two sells for the
    same shares, and never two checks in a row without a working sell."""
    g = Guarded(make_rig())
    g.buy(ref=ref, qty="10")
    bare = 0
    stops: list[Decimal] = []
    for price, trade, lapse in moves:
        if lapse:
            for order in g.open(OrderRole.STOP):
                g.rig.broker.expire(order.client_order_id)
        g.tick(str(price), trade=trade)
        held = g.rig.broker.positions().get(ref.symbol, D(0))
        assert held >= 0
        mine = [o for o in g.rig.store.open_orders() if o.request.ref == ref]
        assert sum((o.remaining for o in mine), D(0)) <= held
        bare = bare + 1 if held and not mine else 0
        assert bare < 2
        stops += [o.request.stop_price for o in mine if o.request.stop_price is not None]
    assert stops == [D(99)] * len(stops)  # a stop never moves


# ------------------------------------------------------------------ bots and instruments kept apart


def test_each_position_is_judged_on_its_own(g: Guarded) -> None:
    """Two instruments and two bots: only the breached position of its own bot is sold."""
    g.buy(ref=COIN, qty="0.5", stop="99")
    g.rig.oms.submit(g.rig.entry(qty="10", stop="80", key="r2"))
    g.rig.oms.submit(g.rig.entry(ref=COIN, qty="0.25", stop="80", key="r3", bot="b2"))
    g.tick("100")
    waiting = g.rig.oms.submit(g.rig.entry(qty="1", limit="10", stop="9", key="r4"))
    held = [(p.bot_id, p.ref, p.quantity) for p in open_positions(g.rig.oms.orders())]
    assert held == [("b1", COIN, D("0.5")), ("b1", STOCK, D(10)), ("b2", COIN, D("0.25"))]
    g.tick("98", trade=False)
    assert g.open(OrderRole.EXIT) == []  # one check each isn't two for either
    g.tick("98", trade=False)
    (sold,) = g.open(OrderRole.EXIT)
    assert (sold.request.bot_id, sold.request.ref) == ("b1", COIN)
    assert sold.request.quantity == D("0.5")
    stops = {(o.request.bot_id, o.request.ref) for o in g.open(OrderRole.STOP)}
    assert stops == {("b1", STOCK), ("b2", COIN)}
    kept = g.rig.store.get(waiting.client_order_id)
    assert kept is not None
    assert kept.is_open  # the stock's entry isn't touched by the coin's stop


def test_a_lapsed_stop_of_a_small_position_is_replaced(g: Guarded) -> None:
    g.buy(ref=COIN, qty="0.5")
    g.rig.broker.expire(g.open(OrderRole.STOP)[0].client_order_id)
    g.tick("99")  # exactly at the stop isn't below it
    assert g.open(OrderRole.EXIT) == []
    g.tick("99")
    (stop,) = g.open(OrderRole.STOP)
    assert stop.request.quantity == D("0.5")


def test_resuming_keeps_the_days_marks(g: Guarded) -> None:
    g.limits = LossLimits(daily_loss=D("0.05"), max_loss=D("0.03"))
    g.buy(stop="90")
    g.tick("94")
    g.guard.resume("b1")
    state = g.guard.state("b1")
    assert state is not None
    assert (state.halted, state.peak_pnl, state.day_start_pnl) == (False, D(-300), D(0))


def test_problems_name_the_bot_and_the_instrument(g: Guarded) -> None:
    g.buy(qty="10")
    g.rig.broker.expire(g.open(OrderRole.STOP)[0].client_order_id)
    g.rig.broker.reject_symbols.add("AAPL")
    g.tick("101")
    g.tick("101")
    assert g.events("loss_guard_failed") == [
        {"bot_id": "b1", "symbol": "AAPL", "detail": "broker rejected: AAPL not tradable"}
    ]


def test_pnl_skips_other_bots_and_closed_instruments(g: Guarded) -> None:
    g.rig.oms.submit(g.rig.entry(ref=COIN, qty="1", key="r0", bot="b2"))
    g.buy(qty="1")
    g.rig.oms.submit(g.rig.exit("1", limit="100"))
    g.tick("100")
    g.rig.oms.submit(g.rig.entry(ref=COIN, qty="1", stop="90", key="r2"))
    g.tick("100")
    assert bot_pnl(g.rig.oms.orders(), "b1", {COIN: D(103)}.get) == 3


def test_adding_a_little_averages_the_price_and_keeps_waiting_for_the_rest(g: Guarded) -> None:
    g.buy(ref=COIN, qty="0.5", stop="90")
    g.rig.oms.submit(g.rig.entry(ref=COIN, qty="0.5", limit="80", stop="70", key="r2"))
    g.tick("100", trade=False)
    (pos,) = open_positions(g.rig.oms.orders())
    assert pos.entering
    g.rig.broker.set_price("BTC/USD", D(80))
    g.rig.oms.sync()
    (pos,) = open_positions(g.rig.oms.orders())
    assert [pos.quantity, pos.average_price, pos.stop, pos.entering] == [1, 90, 90, False]


def test_an_exit_counts_only_its_own_bots_shares(g: Guarded) -> None:
    g.buy(qty="10", stop="90")
    g.rig.oms.submit(g.rig.entry(qty="7", stop="90", key="r2", bot="b2"))
    g.tick("100")
    assert g.rig.oms.submit(g.rig.exit("17")).request.quantity == 10


# ------------------------------------------------------------------ remainders (spec 020)


def dusty(quantity: str) -> Guarded:
    """A bot holding ``quantity`` BTC with no stop, on a venue that trades from 0.00002 BTC."""
    spec = InstrumentSpec(COIN, "USD", D("0.01"), D("0.000000001"), None, D("0.00002"))
    rig = make_rig(specs={COIN: spec})
    guarded = Guarded(rig, specs={COIN: spec})
    rig.broker.reject_stops = True
    rig.oms.submit(rig.entry(quantity, "100", ref=COIN))
    rig.broker.set_price("BTC/USD", D(100))
    rig.oms.sync()
    return guarded


def test_a_remainder_too_small_to_trade_sends_no_orders() -> None:
    g = dusty("0.000019999")
    calls = g.rig.broker.submit_calls
    for price in ("100", "100", "100", "50", "50", "50"):  # no stop, then below it
        g.prices[COIN] = D(price)
        g.guard.check([g.bot()])
    assert g.rig.broker.submit_calls == calls  # each refusal would count as a broker error
    assert "loss_guard_failed" not in g.rig.events.kinds()


def test_the_smallest_tradable_position_is_still_protected() -> None:
    g = dusty("0.00002")
    g.rig.broker.reject_stops = False
    g.guard.check([g.bot()])
    g.guard.check([g.bot()])
    (stop,) = [o for o in g.rig.oms.orders() if o.is_open]
    assert (stop.request.role, stop.request.quantity) == (OrderRole.STOP, D("0.00002"))


def test_a_refused_stop_is_retried_at_once_for_another_quantity() -> None:
    g = dusty("0.0001")
    g.guard.check([g.bot()])
    g.guard.check([g.bot()])  # refused, and not repeated for the same quantity today
    calls = g.rig.broker.submit_calls
    g.guard.check([g.bot()])
    assert g.rig.broker.submit_calls == calls
    g.rig.broker.reject_stops = False
    (entry,) = [o for o in g.rig.oms.orders() if o.request.role is OrderRole.ENTRY]
    g.rig.store.put(replace(entry, fee_quantity=D("0.00000025")))
    g.guard.check([g.bot()])
    (stop,) = [o for o in g.rig.oms.orders() if o.is_open]
    assert stop.request.quantity == D("0.00009975")


# ------------------------------------------------------------------ a fee that isn't booked yet


def unbooked() -> Guarded:
    """1 BTC bought at 100 with a stop at 95; the account doesn't show it yet."""
    rig = make_rig(specs=FINE_SPECS, coin_fee_rate=D("0.0025"))
    rig.broker.hidden_position = True
    g = Guarded(rig, specs=dict(FINE_SPECS))
    g.buy(ref=COIN, qty="1", stop="95")
    return g


def test_a_replacement_stop_asks_only_for_what_was_surely_received() -> None:
    g = unbooked()
    (stop,) = g.open(OrderRole.STOP)
    g.rig.broker.expire(stop.client_order_id)
    g.tick("100")
    g.tick("100")
    (again,) = g.open(OrderRole.STOP)
    assert again.request.quantity == D("0.9975")
    assert again.status is OrderStatus.ACCEPTED


def test_no_second_stop_is_placed_for_a_fee_that_is_not_booked() -> None:
    g = unbooked()
    for _ in range(4):
        g.tick("100")
    assert [o.request.quantity for o in g.open(OrderRole.STOP)] == [D("0.9975")]


def test_a_resting_loss_exit_keeps_its_place_while_the_fee_is_not_booked() -> None:
    g = unbooked()
    g.tick("94", trade=False)
    for _ in range(5):
        g.tick("94", trade=False)
    exits = [o for o in g.rig.oms.orders() if o.request.role is OrderRole.EXIT]
    assert [(o.request.quantity, o.is_open) for o in exits] == [(D("0.9975"), True)]


def test_a_stop_is_never_larger_than_what_no_other_order_sells() -> None:
    g = Guarded(make_rig())
    g.buy(qty="10", stop="90")  # its stop covers all 10
    extra = replace(
        g.rig.exit("5"),
        role=OrderRole.STOP,
        order_type=OrderType.STOP_LIMIT,
        stop_price=D(90),
        client_order_id="extra",
    )
    refused = g.rig.oms.submit(extra)
    assert (refused.status, refused.detail) == (
        OrderStatus.REJECTED,
        "not sent: nothing left to sell",
    )
