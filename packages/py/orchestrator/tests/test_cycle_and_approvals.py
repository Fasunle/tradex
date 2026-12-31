from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from tradex_core.market import InstrumentRef
from tradex_core.settings import TradingMode
from tradex_execution.model import Order, OrderRequest, OrderRole, OrderStatus, OrderType, Side
from tradex_orchestrator.approvals import ProposalStatus
from tradex_orchestrator.autonomy import Autonomy
from tradex_orchestrator.cycle import BotRun
from tradex_orchestrator.fusion import ReportVerdict
from tradex_orchestrator.snapshot import EquityMarks, snapshot
from tradex_orchestrator.testing import COIN, STOCK, PaperWorld, ScriptedStrategy, report, signal
from tradex_quant.strategy import Direction, MarketContext
from tradex_quant.testing import close_series
from tradex_risk.engine import RiskEngine
from tradex_risk.gate import RiskGate
from tradex_risk.limits import PRESETS, RiskLevel
from tradex_risk.model import Decision

D = Decimal


def test_l2_entry_goes_to_the_oms_fills_and_gets_a_stop() -> None:
    w = PaperWorld()
    w.reports.reports["AAPL"] = report()
    result = w.cycle.run(w.bot(Autonomy.L2, signal()))
    assert len(result.sent) == 1
    order = w.store.get(result.sent[0])
    assert order is not None
    assert order.request.reservation_id == "res-1"
    assert order.request.quantity > 0
    w.move(STOCK, "100")
    w.oms.sync()
    assert w.store.get(result.sent[0]).status is OrderStatus.FILLED  # type: ignore[union-attr]
    assert w.gate.reservations() == ()
    stops = [o for o in w.store.orders() if o.request.role is OrderRole.STOP]
    assert len(stops) == 1  # bracket leg at the broker
    assert "cycle_finished" in w.events.kinds()


def test_downsized_proposal_is_half_the_confirmed_size() -> None:
    confirmed, downsized = PaperWorld(), PaperWorld()
    confirmed.reports.reports["AAPL"] = report()
    a = confirmed.cycle.run(confirmed.bot(Autonomy.L2, signal()))
    b = downsized.cycle.run(downsized.bot(Autonomy.L2, signal()))  # no research -> downsize
    qa = confirmed.store.get(a.sent[0]).request.quantity  # type: ignore[union-attr]
    qb = downsized.store.get(b.sent[0]).request.quantity  # type: ignore[union-attr]
    assert qb < qa
    assert qb <= qa / 2 + 1  # half, up to lot rounding


def test_l1_queues_with_the_reservation_held_then_approve_sends() -> None:
    w = PaperWorld()
    result = w.cycle.run(w.bot(Autonomy.L1, signal()))
    assert result.sent == []
    (pid,) = result.queued
    assert [r.id for r in w.gate.reservations()] == [pid]
    assert [p.id for p in w.queue.pending()] == [pid]
    approved = w.queue.approve(pid, "me")
    assert approved is not None
    assert approved.status is ProposalStatus.APPROVED
    assert approved.decided_by == "me"
    assert w.store.get(approved.client_order_id or "") is not None
    assert w.queue.approve(pid, "me") == approved  # idempotent
    w.move(STOCK, "99")
    w.oms.sync()
    assert w.gate.reservations() == ()
    assert "proposal_approved" in w.events.kinds()


def test_l1_reject_expire_and_stale_release_the_reservation() -> None:
    w = PaperWorld()
    run = w.bot(Autonomy.L1, signal(), signal(COIN, stop="48000"))
    first = w.cycle.run(run)
    stock_id, coin_id = first.queued
    assert w.queue.reject(stock_id, "me", "not today").status is ProposalStatus.REJECTED  # type: ignore[union-attr]
    assert w.queue.reject(stock_id, "me") is not None  # no-op, reservation not released twice
    w.clock.at += timedelta(hours=1)  # crypto TTL
    expired = w.queue.expire_due()
    assert [p.id for p in expired] == [coin_id]
    assert w.gate.reservations() == ()
    second = w.cycle.run(run)
    pid = second.queued[0]
    w.move(STOCK, "102")  # 2% away: outside the 0.5% equity band
    stale = w.queue.approve(pid, "me")
    assert stale is not None
    assert stale.status is ProposalStatus.STALE
    assert pid not in {r.id for r in w.gate.reservations()}
    assert w.queue.approve("unknown", "me") is None
    assert w.queue.reject("unknown", "me") is None


def test_approve_after_expiry_and_restart_expiry() -> None:
    w = PaperWorld()
    pid = w.cycle.run(w.bot(Autonomy.L1, signal())).queued[0]
    w.clock.at += timedelta(hours=5)
    assert w.queue.approve(pid, "me").status is ProposalStatus.EXPIRED  # type: ignore[union-attr]
    pid2 = w.cycle.run(w.bot(Autonomy.L1, signal())).queued[0]
    restarted = w.queue.expire_all("restart")
    assert [p.id for p in restarted] == [pid2]
    assert restarted[0].detail == "restart"


def test_approval_failures() -> None:
    w = PaperWorld()
    pid = w.cycle.run(w.bot(Autonomy.L1, signal())).queued[0]
    w.broker.reject_symbols.add("AAPL")
    failed = w.queue.approve(pid, "me")
    assert failed is not None
    assert failed.status is ProposalStatus.FAILED
    assert w.gate.reservations() == ()  # the OMS released it on the broker reject
    w.broker.reject_symbols.clear()
    w.specs = {}
    w.queue._specs = {}
    pid2 = w.cycle.run(w.bot(Autonomy.L1, signal())).queued
    assert pid2 == []  # no rules: the risk engine rejects up front


def test_queue_refuses_unapproved_decisions() -> None:
    w = PaperWorld()
    with pytest.raises(ValueError, match="approved"):
        w.queue.enqueue(
            Decision(False, D(0), None, ()), bot_id="b1", ref=STOCK, entry_price=D(100), reason="x"
        )


def test_l0_logs_only_and_never_reserves() -> None:
    w = PaperWorld()
    result = w.cycle.run(w.bot(Autonomy.L0, signal()))
    assert result.logged_only == ["AAPL"]
    assert w.gate.reservations() == ()
    assert w.broker.submit_calls == 0


def test_vetoed_symbols_never_reach_the_gate() -> None:
    w = PaperWorld()
    w.reports.reports["AAPL"] = report(verdict=ReportVerdict.AVOID)
    result = w.cycle.run(w.bot(Autonomy.L2, signal()))
    assert result.skipped == ["AAPL: vetoed"]
    assert "risk_decision" not in w.events.kinds()


def test_exits_bypass_approval_and_research_can_trigger_them() -> None:
    w = PaperWorld()
    w.cycle.run(w.bot(Autonomy.L2, signal(stop="90")))
    w.move(STOCK, "100")
    w.oms.sync()
    held = w.oms.positions()["AAPL"]
    flat = signal(direction=Direction.FLAT, stop=None)
    result = w.cycle.run(w.bot(Autonomy.L1, flat))
    assert result.queued == []
    assert len(result.sent) == 1
    exit_order = w.store.get(result.sent[0])
    assert exit_order is not None
    assert exit_order.request.role is OrderRole.EXIT
    assert exit_order.request.quantity == held
    # a held symbol with a fresh negative report and no signal is exited too
    w2 = PaperWorld()
    w2.cycle.run(w2.bot(Autonomy.L2, signal(stop="90")))
    w2.move(STOCK, "100")
    w2.oms.sync()
    w2.reports.reports["AAPL"] = report(verdict=ReportVerdict.BEARISH)
    w2.clock.at += timedelta(minutes=1)
    out = w2.cycle.run(w2.bot(Autonomy.L2))
    assert len(out.sent) == 1


def test_rejections_and_duplicate_entries_are_reported() -> None:
    w = PaperWorld()
    first = w.cycle.run(w.bot(Autonomy.L2, signal()))
    assert len(first.sent) == 1
    second = w.cycle.run(w.bot(Autonomy.L2, signal()))  # entry still working
    assert second.sent == []
    assert second.rejected
    no_rules = PaperWorld()
    no_rules.cycle._specs = {}
    out = no_rules.cycle.run(no_rules.bot(Autonomy.L2, signal()))
    assert out.rejected == ["AAPL: no trading rules"]
    assert no_rules.gate.reservations() == ()
    flat = signal(direction=Direction.FLAT, stop=None)
    held = PaperWorld()
    held.cycle.run(held.bot(Autonomy.L2, signal()))
    held.move(STOCK, "100")
    held.oms.sync()
    held.cycle._specs = {}
    assert held.cycle.run(held.bot(Autonomy.L2, flat)).rejected == ["AAPL: no trading rules"]


def test_a_remainder_too_small_to_sell_does_not_count_as_held() -> None:
    """Else the bot could neither buy the coin again nor sell what's left (spec 020)."""
    w = PaperWorld()
    w.reports.reports["BTC/USD"] = report("BTC/USD", ReportVerdict.AVOID)
    request = OrderRequest(
        "old",
        "b1",
        COIN,
        Side.BUY,
        OrderRole.ENTRY,
        OrderType.LIMIT,
        D("0.00007"),
        D(50_000),
        attach_stop=D(45_000),
        reservation_id="r",
    )
    now = w.clock.now()
    w.store.put(Order(request, OrderStatus.FILLED, now, now, filled_quantity=D("0.00007")))
    assert w.cycle.run(w.bot(Autonomy.L2)).rejected == []  # no exit is tried
    w.reports.reports["BTC/USD"] = report("BTC/USD")
    assert len(w.cycle.run(w.bot(Autonomy.L2, signal(COIN, stop="48000"))).sent) == 1


def test_too_small_entry_releases_its_reservation() -> None:
    w = PaperWorld()
    w.cycle._specs = {
        STOCK: type(w.specs[STOCK])(STOCK, "USD", D("0.01"), D(100_000), None)  # huge lot
    }
    out = w.cycle.run(w.bot(Autonomy.L2, signal()))
    assert out.rejected
    assert "rounds to zero" in out.rejected[0]
    assert w.gate.reservations() == ()


def test_strategy_errors_surface_to_the_caller() -> None:
    w = PaperWorld()
    with pytest.raises(RuntimeError):
        w.cycle.run(BotRun("b1", ScriptedStrategy(error=RuntimeError("bad data")), Autonomy.L2))


def test_approve_without_rules_or_with_an_unbuildable_order_fails_cleanly() -> None:
    w = PaperWorld()
    pid = w.cycle.run(w.bot(Autonomy.L1, signal())).queued[0]
    w.queue._specs = {}
    failed = w.queue.approve(pid, "me")
    assert failed is not None
    assert failed.status is ProposalStatus.FAILED
    assert failed.detail == "no trading rules"
    w.queue._specs = w.specs
    pid2 = w.cycle.run(w.bot(Autonomy.L1, signal())).queued[0]
    w.queue._specs = {STOCK: type(w.specs[STOCK])(STOCK, "USD", D("0.01"), D(100_000), None)}
    unbuildable = w.queue.approve(pid2, "me")
    assert unbuildable is not None
    assert unbuildable.status is ProposalStatus.FAILED
    assert "rounds to zero" in unbuildable.detail
    assert w.gate.reservations() == ()


def test_the_oms_duplicate_guard_is_the_last_line_of_defence() -> None:
    w = PaperWorld()
    w.cycle.run(w.bot(Autonomy.L2, signal()))
    # after a restart the gate has no reservations and the portfolio view is stale (doesn't
    # show the working order): the gate approves again, but the OMS still refuses to send
    fresh = RiskGate(RiskEngine(PRESETS[RiskLevel.MODERATE]), w.book, mode=TradingMode.PAPER)
    w.cycle._gate = fresh
    w.oms._gate = fresh  # after a real restart the OMS and the cycle share the new gate
    w.view.portfolio = lambda: snapshot(  # type: ignore[method-assign]
        [],
        cash=D(100_000),
        prices=w.prices,
        trading_capital=D(100_000),
        marks=EquityMarks(D(100_000), D(100_000), D(100_000)),
        specs=w.specs,
    )
    out = w.cycle.run(w.bot(Autonomy.L2, signal()))
    assert out.sent == []
    assert "already has an entry" in out.rejected[0]
    assert fresh.reservations() == ()  # the refused entry's reservation was released
    assert w.broker.submit_calls == 1


def test_a_loss_limit_rejects_one_bots_waiting_proposals() -> None:
    """Spec 015: only that bot's, and their reservations are freed."""
    w = PaperWorld()
    queued = w.cycle.run(w.bot(Autonomy.L1, signal(), signal(COIN, stop="48000"))).queued
    other = replace(w.queue.pending()[0], id="other", bot_id="b2")
    w.approvals.put(other)
    done = w.queue.reject_for_bot("b1", "daily loss limit reached")
    assert sorted(p.id for p in done) == sorted(queued)
    assert {(p.status, p.decided_by, p.detail) for p in done} == {
        (ProposalStatus.REJECTED, None, "daily loss limit reached")
    }
    assert [p.id for p in w.queue.pending()] == ["other"]
    assert w.gate.reservations() == ()


def test_the_result_says_what_happened_to_each_instrument() -> None:
    """Shown by "Run now" (spec 016)."""

    def checked(w: PaperWorld, autonomy: Autonomy, **kw: object) -> str:
        return w.cycle.run(w.bot(autonomy, replace(signal(), **kw))).checked["AAPL"]  # type: ignore[arg-type]

    assert checked(PaperWorld(), Autonomy.L1) == "wants to buy: waiting for your approval"
    assert checked(PaperWorld(), Autonomy.L0) == ("signal only: this bot doesn't send orders (L0)")
    w = PaperWorld()
    assert checked(w, Autonomy.L2).startswith("buy order sent for ")
    assert checked(w, Autonomy.L2).startswith("not sent: ")  # one is already working
    w = PaperWorld()
    w.broker.reject_symbols.add("AAPL")
    assert checked(w, Autonomy.L2).startswith("buy order refused: broker rejected")
    w = PaperWorld()
    w.reports.reports["AAPL"] = report(verdict=ReportVerdict.AVOID)
    assert checked(w, Autonomy.L1) == "wants to buy, but research says no"
    no_stop = checked(PaperWorld(), Autonomy.L1, stop_hint=None)
    assert no_stop == "wants to buy, but has no stop loss level"
    flat = PaperWorld()
    result = flat.cycle.run(flat.bot(Autonomy.L1, replace(signal(), direction=Direction.FLAT)))
    assert result.checked == {}  # nothing to sell isn't news; the strategy explains the rest
    assert result.prices_to is None


def test_an_instrument_without_a_signal_gets_the_strategys_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Explained(ScriptedStrategy):
        def explain(self, ctx: MarketContext) -> dict[InstrumentRef, str]:
            return {STOCK: "too calm"}

    series = {STOCK: close_series([1.0, 2.0], "AAPL"), COIN: close_series([1.0], "BTC/USD")}
    w = PaperWorld()
    monkeypatch.setattr(w.view, "context", lambda _bot, at: MarketContext(at, series))
    result = w.cycle.run(BotRun("b1", Explained(), Autonomy.L1))
    assert result.checked == {STOCK.symbol: "too calm", COIN.symbol: "no signal"}
    assert result.prices_to == series[STOCK].bars[-1].ts  # the newest of them
    plain = w.cycle.run(w.bot(Autonomy.L1))
    assert plain.checked == {STOCK.symbol: "no signal", COIN.symbol: "no signal"}
