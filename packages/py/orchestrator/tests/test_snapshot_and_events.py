"""The portfolio the risk gate sees, and the event payloads the dashboard reads."""

from decimal import Decimal

from tradex_core.market import InstrumentRef
from tradex_execution.model import Order, OrderRequest, OrderRole, OrderStatus, OrderType, Side
from tradex_execution.testing import SPECS
from tradex_orchestrator.approvals import ProposalStatus
from tradex_orchestrator.autonomy import Autonomy
from tradex_orchestrator.fusion import ReportVerdict
from tradex_orchestrator.snapshot import EquityMarks, holdings, snapshot
from tradex_orchestrator.testing import COIN, STOCK, T0, PaperWorld, report, signal

D = Decimal
MARKS = EquityMarks(peak=D(1000), day_start=D(900), week_start=D(800))


def order(
    side: Side,
    filled: str,
    *,
    bot: str = "b1",
    ref: InstrumentRef = STOCK,
    status: OrderStatus = OrderStatus.FILLED,
) -> Order:
    role = OrderRole.ENTRY if side is Side.BUY else OrderRole.EXIT
    request = OrderRequest(
        f"{bot}-{ref.symbol}-{side}-{filled}",
        bot,
        ref,
        side,
        role,
        OrderType.LIMIT,
        D(10),
        D(100),
        attach_stop=D(90) if side is Side.BUY else None,
        reservation_id="r" if side is Side.BUY else None,
    )
    return Order(request, status, T0, T0, filled_quantity=D(filled))


def test_sells_reduce_holdings_and_closed_positions_disappear() -> None:
    orders = [
        order(Side.BUY, "10"),
        order(Side.SELL, "4"),
        order(Side.BUY, "1", ref=COIN),
        order(Side.BUY, "3", bot="b2"),
        order(Side.SELL, "3", bot="b2"),
    ]
    assert holdings(orders) == {("b1", STOCK): D(6), ("b1", COIN): D(1)}


def test_snapshot_values_positions_on_top_of_cash() -> None:
    p = snapshot(
        [
            order(Side.BUY, "2", bot="b2"),
            order(Side.BUY, "3", ref=COIN),
            order(Side.BUY, "5"),
            order(Side.BUY, "0", ref=COIN, bot="b3", status=OrderStatus.ACCEPTED),
        ],
        cash=D(500),
        prices={STOCK: D(100), COIN: D(20)},
        trading_capital=D(2000),
        marks=MARKS,
        orders_today=7,
        specs=SPECS,
    )
    assert [(h.bot_id, h.ref, h.quantity, h.market_value) for h in p.holdings] == [
        ("b1", STOCK, D(5), D(500)),
        ("b1", COIN, D(3), D(60)),
        ("b2", STOCK, D(2), D(200)),
    ]
    assert all(h.tradable for h in p.holdings)
    assert (p.equity, p.cash, p.trading_capital) == (D(1260), D(500), D(2000))
    assert (p.peak_equity, p.day_start_equity, p.week_start_equity) == (D(1260), D(900), D(800))
    assert p.open_order_refs == frozenset({COIN})  # only entries still working
    assert p.orders_today == 7


def test_a_remainder_too_small_to_sell_is_in_the_equity_but_not_a_position() -> None:
    p = snapshot(
        [order(Side.BUY, "3.00007", ref=COIN), order(Side.SELL, "3", ref=COIN)],
        cash=D(500),
        prices={COIN: D(10_000)},
        trading_capital=D(2000),
        marks=MARKS,
        specs=SPECS,
    )
    (rest,) = p.holdings
    assert (rest.quantity, rest.market_value, rest.tradable) == (D("0.00007"), D("0.7"), False)
    assert p.equity == D("500.7")


def test_unpriced_positions_count_as_zero_and_a_lower_equity_keeps_the_peak() -> None:
    working_exit = order(Side.SELL, "0", status=OrderStatus.ACCEPTED)
    p = snapshot(
        [order(Side.BUY, "5"), working_exit],
        cash=D(500),
        prices={},
        trading_capital=D(2000),
        marks=MARKS,
        specs={},
    )
    assert p.holdings[0].market_value == 0
    assert (p.equity, p.peak_equity, p.orders_today) == (D(500), D(1000), 0)
    assert p.open_order_refs == frozenset()  # a working exit doesn't block entries


def test_a_queued_and_approved_entry_emits_the_full_trail() -> None:
    w = PaperWorld()
    w.reports.reports["AAPL"] = report()
    (pid,) = w.cycle.run(w.bot(Autonomy.L1, signal())).queued
    w.queue.approve(pid, "me")
    proposal = {
        "proposal_id": pid,
        "bot_id": "b1",
        "symbol": "AAPL",
        "quantity": "150",  # 15% of 100k at $100: the moderate position cap
        "detail": "",
    }
    trail = [e for e in w.events.events if e[0] != "order_submitted"]
    assert trail == [
        (
            "signal",
            {
                "bot_id": "b1",
                "symbol": "AAPL",
                "direction": "long",
                "strength": "1.0",
                "reason": "test signal",
                "verdict": "confirm",
                "verdict_reason": "bullish, conviction 4",
                "skipped": None,
            },
        ),
        (
            "risk_decision",
            {
                "bot_id": "b1",
                "symbol": "AAPL",
                "intent": "entry",
                "approved": True,
                "quantity": "150",
                "reason": "approved",
            },
        ),
        ("proposal_queued", {**proposal, "status": "pending"}),
        ("cycle_finished", {"bot_id": "b1", "signals": 1, "queued": 1, "sent": 0}),
        ("proposal_approved", {**proposal, "status": "approved"}),
    ]


def test_a_vetoed_signal_says_why() -> None:
    w = PaperWorld()
    w.reports.reports["AAPL"] = report(verdict=ReportVerdict.AVOID)
    w.cycle.run(w.bot(Autonomy.L2, signal()))
    kind, payload = w.events.events[0]
    assert kind == "signal"
    assert (payload["verdict"], payload["skipped"]) == ("veto", "vetoed")
    assert payload["verdict_reason"] == "research verdict avoid"


def test_rejections_record_who_decided_and_why() -> None:
    w = PaperWorld()
    run = w.bot(Autonomy.L1, signal())
    explained = w.queue.reject(w.cycle.run(run).queued[0], "me", "not today")
    silent = w.queue.reject(w.cycle.run(run).queued[0], "me")
    assert explained is not None
    assert silent is not None
    assert (explained.decided_by, explained.detail) == ("me", "not today")
    assert (silent.decided_by, silent.detail) == ("me", "rejected")
    assert w.events.kinds().count("proposal_rejected") == 2


def test_approving_exactly_at_the_deadline_is_too_late() -> None:
    w = PaperWorld()
    pid = w.cycle.run(w.bot(Autonomy.L1, signal())).queued[0]
    w.clock.at = w.queue.pending()[0].expires_at
    late = w.queue.approve(pid, "me")
    assert late is not None
    assert (late.status, late.decided_by) == (ProposalStatus.EXPIRED, "me")
    assert late.detail == "expired before approval"
    assert w.gate.reservations() == ()
