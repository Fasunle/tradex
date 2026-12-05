"""End-to-end paper flow (spec 009): signal → risk gate → approval → OMS → fill → stop →
reconciliation, on the simulated broker with the real gate and OMS. One bot crashing doesn't
stop the others."""

import asyncio
from decimal import Decimal

from tradex_execution.model import OrderRole, OrderStatus
from tradex_execution.reconcile import Reconciler
from tradex_execution.supervisor import BotSupervisor
from tradex_orchestrator.autonomy import Autonomy
from tradex_orchestrator.cycle import BotRun
from tradex_orchestrator.testing import COIN, STOCK, PaperWorld, ScriptedStrategy, report, signal

D = Decimal


def test_paper_day_end_to_end() -> None:
    w = PaperWorld("stocks", "crypto")
    w.reports.reports["AAPL"] = report()
    rec = Reconciler(
        w.oms,
        w.broker,
        w.gate,
        w.clock,
        w.events,
        lot_steps={"AAPL": D(1), "BTC/USD": D("0.0001")},
    )
    rec.run()  # baseline
    stocks = w.bot(Autonomy.L1, signal(), bot_id="stocks")
    crypto = w.bot(Autonomy.L2, signal(COIN, stop="48000"), bot_id="crypto")

    # 1. the cycle: stocks waits for approval, crypto goes straight out
    queued = w.cycle.run(stocks).queued
    sent = w.cycle.run(crypto).sent
    assert len(queued) == 1
    assert len(sent) == 1

    # 2. you approve the stock proposal; the market trades through both limits
    w.queue.approve(queued[0], "me")
    w.move(STOCK, "100")
    w.move(COIN, "50000")
    w.oms.sync()  # fills, commits, protective stops
    filled = [o for o in w.store.orders() if o.request.role is OrderRole.ENTRY]
    assert {o.status for o in filled} == {OrderStatus.FILLED}
    stops = [o for o in w.store.orders() if o.request.role is OrderRole.STOP]
    assert {s.request.ref for s in stops} == {STOCK, COIN}  # bracket leg + OMS stop
    assert w.gate.reservations() == ()

    # 3. reconciliation agrees with the broker
    report_ = rec.run()
    assert not report_.halted
    assert report_.mismatches == ()

    # 4. the stock stop triggers: the position closes at the broker and in our books
    w.move(STOCK, "95")
    w.oms.sync()
    assert "AAPL" not in w.oms.positions()
    assert not rec.run().halted


def test_one_bot_crashing_does_not_stop_the_others() -> None:
    w = PaperWorld("good", "bad")
    sup = BotSupervisor(w.events)
    good = w.bot(Autonomy.L2, signal(), bot_id="good")
    bad = BotRun("bad", ScriptedStrategy(error=RuntimeError("feed broke")), Autonomy.L2)

    async def step(run: BotRun) -> None:
        w.cycle.run(run)

    ok = asyncio.run(sup.run_cycle({"good": lambda: step(good), "bad": lambda: step(bad)}))
    assert ok == ["good"]
    assert "bad" in sup.halted
    assert len(w.store.orders()) == 1
