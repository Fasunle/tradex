"""``CommandProcessor`` (spec 010): dashboard commands run inside the engine, through the
approval queue, risk gate, OMS and capital book, on SQLite with the simulated broker."""

import asyncio
import itertools
from dataclasses import replace
from decimal import Decimal
from typing import Any, cast

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy.engine import Engine

from tradex_core.settings import Settings, TradingMode
from tradex_db.audit_store import SqlAuditLog
from tradex_db.bot_marks_store import SqlBotMarkStore
from tradex_db.commands import Command, CommandKind, CommandStatus
from tradex_db.equity_store import SqlEquityStore
from tradex_db.models import BotStatus
from tradex_db.snapshot_store import SqlSnapshotStore
from tradex_engine.commands import CommandProcessor
from tradex_engine.orchestration_store import bot_row, load_bots, update_bot
from tradex_engine.runtime import STATE_KEY, Runtime, positions, risk_profile
from tradex_engine.testing import BOT, BTC, TUESDAY, Feed, make_db, runtime, seed, sim_broker
from tradex_execution.broker import Broker
from tradex_execution.model import OrderRole, OrderStatus
from tradex_execution.simulated import SimulatedBroker
from tradex_execution.testing import RecordingEvents
from tradex_orchestrator.snapshot import holdings
from tradex_quant.strategies import REGISTRY
from tradex_risk.limits import PRESETS, RiskLevel

D = Decimal
REASON = "checked every position by hand"
_keys = itertools.count()


@pytest.fixture
def db() -> Engine:
    engine = make_db()
    seed(engine)
    return engine


@pytest.fixture
def broker() -> SimulatedBroker:
    return sim_broker()


@pytest.fixture
def rt(db: Engine, broker: SimulatedBroker) -> Runtime:
    r = runtime(db, broker)
    r.startup()
    return r


def run(rt: Runtime, kind: CommandKind, *, reauth: bool = False, **payload: Any) -> Command:
    command, _ = rt.command_store.enqueue(
        kind=kind,
        payload=payload,
        actor="me",
        reauthenticated=reauth,
        idempotency_key=f"k{next(_keys)}",
        at=TUESDAY,
    )
    rt.process_commands()
    done = rt.command_store.get(command.id)
    assert done is not None
    return done


def ok(command: Command) -> dict[str, Any]:
    assert command.status is CommandStatus.DONE, command.result
    assert command.result is not None
    return command.result


def failed(command: Command) -> str:
    assert command.status is CommandStatus.FAILED
    assert command.result is not None
    return str(command.result["error"])


def killed(rt: Runtime) -> bool:
    """Read through a call so mypy doesn't narrow the property across commands."""
    return rt.gate.breakers.killed


def fill_entry(rt: Runtime, broker: SimulatedBroker) -> None:
    """L2 cycle → entry → fill → protective stop (crypto: placed by the OMS)."""
    rt.crypto_cycle()
    broker.set_price("BTC/USD", D(50_000))
    rt.sync_orders()
    rt.sync_orders()


# ------------------------------------------------------------------ approvals


def test_approve_and_reject_go_through_the_queue(broker: SimulatedBroker) -> None:
    db = make_db()
    seed(db, autonomy=1)
    rt = runtime(db, broker)
    rt.startup()
    rt.crypto_cycle()
    (item,) = rt.queue.pending()
    assert ok(run(rt, CommandKind.APPROVE_PROPOSAL, proposal_id=item.id))["status"] == "approved"
    assert len(rt.oms.orders()) == 1
    assert failed(run(rt, CommandKind.APPROVE_PROPOSAL, proposal_id="nope")) == "unknown proposal"
    assert failed(run(rt, CommandKind.REJECT_PROPOSAL, proposal_id="nope")) == "unknown proposal"
    assert failed(run(rt, CommandKind.APPROVE_PROPOSAL)) == "proposal_id is required"
    # approving again or rejecting a finished item does nothing (idempotent queue)
    assert ok(run(rt, CommandKind.REJECT_PROPOSAL, proposal_id=item.id))["status"] == "approved"


# ------------------------------------------------------------------ bots


def test_pause_resume_and_state_snapshot(rt: Runtime, db: Engine) -> None:
    ok(run(rt, CommandKind.PAUSE_BOT, bot_id=BOT))
    bot = rt.gate.bot(BOT)
    assert bot is not None
    assert bot.paused
    row = bot_row(db, BOT)
    assert row is not None
    assert row.status.value == "paused"
    state = SqlSnapshotStore(db).get(STATE_KEY)
    assert state is not None
    assert state.payload["bots"][0]["paused"] is True
    ok(run(rt, CommandKind.RESUME_BOT, bot_id=BOT))
    bot = rt.gate.bot(BOT)
    assert bot is not None
    assert not bot.paused
    assert failed(run(rt, CommandKind.PAUSE_BOT, bot_id="ghost")) == "unknown bot 'ghost'"


def test_publish_state_records_equity_history(rt: Runtime, db: Engine) -> None:
    points = SqlEquityStore(db).points()  # startup published once
    assert len(points) == 1
    portfolio = rt.view.portfolio()
    assert (points[0].equity, points[0].cash) == (portfolio.equity, portfolio.cash)
    assert points[0].trading_capital == portfolio.trading_capital
    rt.publish_state()  # same minute: throttled to one point per 5 minutes
    assert len(SqlEquityStore(db).points()) == 1


def test_publish_state_lists_strategies_and_tells_the_dashboard(
    db: Engine, broker: SimulatedBroker
) -> None:
    events = RecordingEvents()
    rt = runtime(db, broker, events=events)
    rt.publish_state()
    state = rt.snapshots.get(STATE_KEY)
    assert state is not None
    assert state.payload["strategies"] == sorted(REGISTRY)  # the create-bot form's choices
    assert state.payload["simulated_transfers"] is True  # paper on the simulated broker
    assert events.kinds()[-1] == "state_published"  # open pages refresh (spec 012)
    profile = rt.gate.profile
    assert state.payload["limits"] == {  # the health panel shows them (spec 012)
        "daily_loss": str(profile.daily_loss),
        "weekly_loss": str(profile.weekly_loss),
        "cut_drawdown": str(profile.cut_drawdown),
        "kill_drawdown": str(profile.kill_drawdown),
    }


def test_publish_state_marks_each_bot_for_the_day(db: Engine, broker: SimulatedBroker) -> None:
    rt = runtime(db, broker, feed=Feed("51000"))
    rt.startup()
    (mark,) = SqlBotMarkStore(db).marks()
    assert (mark.bot_id, mark.day, mark.unrealized_pnl) == (BOT, TUESDAY.date(), D(0))
    assert mark.allocation == rt.bots[0].bot.allocation
    fill_entry(rt, broker)
    rt.publish_state()
    state = rt.snapshots.get(STATE_KEY)
    assert state is not None
    held = [p for p in state.payload["positions"] if p["bot_id"] == BOT]
    assert held  # the entry filled
    (mark,) = SqlBotMarkStore(db).marks()
    assert mark.unrealized_pnl == sum(D(p["unrealized_pnl"]) for p in held) != 0


def test_a_bot_mark_without_prices_keeps_the_last_known_unrealized(
    db: Engine, broker: SimulatedBroker, monkeypatch: pytest.MonkeyPatch
) -> None:
    rt = runtime(db, broker, feed=Feed("51000"))
    rt.startup()
    fill_entry(rt, broker)
    rt.publish_state()
    known = SqlBotMarkStore(db).marks()[0].unrealized_pnl
    monkeypatch.setattr(rt.view, "price", lambda ref: None)  # no quote and no stored close
    rt.publish_state()
    assert SqlBotMarkStore(db).marks()[0].unrealized_pnl == known


def test_create_bot_needs_reauth_for_an_allocation_and_fits_capital(rt: Runtime) -> None:
    base: dict[str, Any] = {"strategy": "pullback_mr", "asset_class": "equity"}
    assert "re-authentication" in failed(
        run(rt, CommandKind.CREATE_BOT, name="b2", allocation="100", **base)
    )
    assert "exceed trading capital" in failed(  # 10k already allocated to the crypto bot
        run(rt, CommandKind.CREATE_BOT, reauth=True, name="b2", allocation="100", **base)
    )
    created = ok(run(rt, CommandKind.CREATE_BOT, name="b2", allocation="0", **base))
    assert created == {"bot_id": "b2", "status": "paused", "autonomy": 1}
    assert sorted(b.bot.id for b in rt.bots) == ["b2", BOT]
    assert "already exists" in failed(
        run(rt, CommandKind.CREATE_BOT, name="b2", allocation="0", **base)
    )
    assert "unknown strategy" in failed(
        run(
            rt,
            CommandKind.CREATE_BOT,
            name="b3",
            strategy="moon",
            asset_class="equity",
            allocation="0",
        )
    )
    assert "asset_class" in failed(
        run(
            rt,
            CommandKind.CREATE_BOT,
            name="b3",
            strategy="pullback_mr",
            asset_class="fx",
            allocation="0",
        )
    )
    assert "decimal" in failed(run(rt, CommandKind.CREATE_BOT, name="b3", **base))


def test_autonomy_and_allocation_raises_need_reauth(rt: Runtime, db: Engine) -> None:
    assert ok(run(rt, CommandKind.SET_AUTONOMY, bot_id=BOT, level=1))["previous"] == 2  # lower
    assert "re-authentication" in failed(run(rt, CommandKind.SET_AUTONOMY, bot_id=BOT, level=2))
    ok(run(rt, CommandKind.SET_AUTONOMY, reauth=True, bot_id=BOT, level=2))
    assert (
        failed(run(rt, CommandKind.SET_AUTONOMY, bot_id=BOT, level=3)) == "level must be 0, 1 or 2"
    )
    ok(run(rt, CommandKind.SET_ALLOCATION, bot_id=BOT, allocation="5000"))  # lower: free
    assert "re-authentication" in failed(
        run(rt, CommandKind.SET_ALLOCATION, bot_id=BOT, allocation="6000")
    )
    assert "exceed" in failed(
        run(rt, CommandKind.SET_ALLOCATION, reauth=True, bot_id=BOT, allocation="20000")
    )
    row = bot_row(db, BOT)
    assert row is not None
    assert row.allocation == D(5000)
    ok(run(rt, CommandKind.UPDATE_BOT_PARAMS, bot_id=BOT, params={"top_n": 3}))
    assert rt.bots[0].params == {"top_n": 3}
    assert failed(run(rt, CommandKind.UPDATE_BOT_PARAMS, bot_id=BOT, params=[1])) == (
        "params must be an object"
    )


def test_flatten_cancels_the_stop_then_sells(rt: Runtime, broker: SimulatedBroker) -> None:
    fill_entry(rt, broker)
    stops = [o for o in rt.oms.orders() if o.request.role is OrderRole.STOP and o.is_open]
    assert len(stops) == 1
    result = ok(run(rt, CommandKind.FLATTEN_BOT, bot_id=BOT))
    assert stops[0].client_order_id in result["cancelled"]
    assert len(result["exits"]) == 1
    assert result["problems"] == []
    broker.set_price("BTC/USD", D(50_000))
    rt.sync_orders()
    exit_order = next(o for o in rt.oms.orders() if o.client_order_id == result["exits"][0])
    assert exit_order.status is OrderStatus.FILLED
    assert rt.oms.positions() == {}
    bot = rt.gate.bot(BOT)
    assert bot is not None
    assert bot.paused


def test_flatten_reports_what_it_could_not_exit(db: Engine, broker: SimulatedBroker) -> None:
    rt = runtime(db, broker)
    rt.startup()
    fill_entry(rt, broker)
    rt.specs = {}  # trading rules missing: the exit can't be built
    result = ok(run(rt, CommandKind.FLATTEN_BOT, bot_id=BOT))
    assert result["exits"] == []
    assert result["problems"] == ["crypto-trend BTC/USD: no trading rules"]


def test_flatten_leaves_a_remainder_too_small_to_sell(rt: Runtime, broker: SimulatedBroker) -> None:
    fill_entry(rt, broker)
    ((_, ref), held), *_ = holdings(rt.oms.orders()).items()
    rt.specs = {**rt.specs, ref: replace(rt.specs[ref], min_qty=held * 2)}
    rows = len(rt.oms.orders())
    result = ok(run(rt, CommandKind.HALT, reason="leaving for the weekend"))
    assert (result["exits"], result["problems"]) == ([], [])
    assert len(rt.oms.orders()) == rows


def test_halt_flattens_everything_and_rearm_needs_reauth(
    rt: Runtime, broker: SimulatedBroker
) -> None:
    fill_entry(rt, broker)
    result = ok(run(rt, CommandKind.HALT, reason="leaving for the weekend"))
    assert result["halted"] is True
    assert len(result["exits"]) == 1
    assert killed(rt)
    assert "re-authentication" in failed(run(rt, CommandKind.REARM, reason=REASON))
    assert "written reason" in failed(run(rt, CommandKind.REARM, reauth=True, reason="ok"))
    assert ok(run(rt, CommandKind.REARM, reauth=True, reason=REASON))["reset"] == "kill_switch"
    assert not killed(rt)
    rt.gate.halt_reconciliation("drill")
    assert "re-authentication" in failed(run(rt, CommandKind.RESET_RECONCILIATION, reason=REASON))
    ok(run(rt, CommandKind.RESET_RECONCILIATION, reauth=True, reason=REASON))
    assert not rt.gate.breakers.reconciliation_halted


# ------------------------------------------------------------------ delete (spec 013)

_NEW_BOT: dict[str, Any] = {"strategy": "pullback_mr", "asset_class": "equity"}


def test_delete_is_refused_while_running_holding_or_working(
    rt: Runtime, broker: SimulatedBroker
) -> None:
    assert "pause it first" in failed(run(rt, CommandKind.DELETE_BOT, bot_id=BOT))
    rt.crypto_cycle()  # an entry order is working, not filled yet
    ok(run(rt, CommandKind.PAUSE_BOT, bot_id=BOT))
    assert "working order" in failed(run(rt, CommandKind.DELETE_BOT, bot_id=BOT))
    broker.set_price("BTC/USD", D(50_000))
    rt.sync_orders()
    rt.sync_orders()
    rt.oms.cancel(next(o.client_order_id for o in rt.oms.orders() if o.is_open))  # the stop
    assert "flatten it first" in failed(run(rt, CommandKind.DELETE_BOT, bot_id=BOT))
    assert rt.gate.bot(BOT) is not None
    assert failed(run(rt, CommandKind.DELETE_BOT, bot_id="ghost")) == "unknown bot 'ghost'"


def test_delete_is_refused_while_a_proposal_is_pending(broker: SimulatedBroker) -> None:
    db = make_db()
    seed(db, autonomy=1)
    rt = runtime(db, broker)
    rt.startup()
    rt.crypto_cycle()
    (item,) = rt.queue.pending()
    ok(run(rt, CommandKind.PAUSE_BOT, bot_id=BOT))
    assert "pending proposal" in failed(run(rt, CommandKind.DELETE_BOT, bot_id=BOT))
    ok(run(rt, CommandKind.REJECT_PROPOSAL, proposal_id=item.id))
    result = ok(run(rt, CommandKind.DELETE_BOT, bot_id=BOT))
    assert result["archived"] is True  # its proposal is history


def test_a_flattened_bot_is_archived_and_its_name_stays_taken(
    broker: SimulatedBroker, db: Engine
) -> None:
    events = RecordingEvents()
    rt = runtime(db, broker, events=events)
    rt.startup()
    fill_entry(rt, broker)
    ok(run(rt, CommandKind.FLATTEN_BOT, bot_id=BOT))
    broker.set_price("BTC/USD", D(50_000))
    rt.sync_orders()
    result = ok(run(rt, CommandKind.DELETE_BOT, bot_id=BOT))
    assert result == {"bot_id": BOT, "archived": True, "released": "10000"}
    assert rt.gate.bot(BOT) is None  # its allocation no longer counts
    assert rt.bots == []  # the scheduler no longer runs it
    row = bot_row(db, BOT)
    assert row is not None
    assert row.status is BotStatus.DELETED
    assert "bot_deleted" in [k for k, _ in events.events]
    assert any(e.action == "bot_deleted" for e in SqlAuditLog(db).page())
    assert "belonged to a deleted bot" in failed(
        run(rt, CommandKind.CREATE_BOT, name=BOT, allocation="0", **_NEW_BOT)
    )
    assert failed(run(rt, CommandKind.DELETE_BOT, bot_id=BOT)) == f"unknown bot {BOT!r}"
    assert load_bots(db) == []  # a restart doesn't bring it back


def test_a_bot_that_never_did_anything_is_removed_and_its_name_is_free(
    rt: Runtime, db: Engine
) -> None:
    ok(run(rt, CommandKind.CREATE_BOT, name="b2", allocation="0", **_NEW_BOT))
    result = ok(run(rt, CommandKind.DELETE_BOT, bot_id="b2"))
    assert result["archived"] is False
    assert bot_row(db, "b2") is None
    assert SqlBotMarkStore(db).marks(bot_id="b2") == []  # its empty marks go with it
    ok(run(rt, CommandKind.CREATE_BOT, name="b2", allocation="0", **_NEW_BOT))


def test_a_crash_halted_bot_can_be_deleted(rt: Runtime) -> None:
    async def bad() -> None:
        raise RuntimeError("boom")

    asyncio.run(rt.supervisor.run_cycle({BOT: bad}))
    ok(run(rt, CommandKind.DELETE_BOT, bot_id=BOT))
    assert BOT not in rt.supervisor.halted


def test_a_bot_halted_in_the_db_is_off_the_gate_and_can_still_be_deleted(
    broker: SimulatedBroker,
) -> None:
    db = make_db()
    seed(db)
    update_bot(db, BOT, status=BotStatus.HALTED)
    rt = runtime(db, broker)
    rt.startup()
    assert rt.gate.bot(BOT) is None
    result = ok(run(rt, CommandKind.DELETE_BOT, bot_id=BOT))
    assert result["archived"] is False  # never loaded, never traded: removed outright
    assert bot_row(db, BOT) is None


# ------------------------------------------------------------------ capital


def test_simulated_deposit_then_approve_to_trading_then_lock(rt: Runtime) -> None:
    assert ok(run(rt, CommandKind.SIMULATED_TRANSFER, amount="500"))["trading_capital"] == "10000"
    assert rt.book.balances().vault.amount == D(500)  # deposits land in the vault
    assert "re-authentication" in failed(run(rt, CommandKind.MOVE_TO_TRADING, amount="500"))
    moved = ok(run(rt, CommandKind.MOVE_TO_TRADING, reauth=True, amount="500"))
    assert moved["trading_capital"] == "10500"
    assert ok(run(rt, CommandKind.LOCK_TO_VAULT, amount="100"))["trading_capital"] == "10400"
    assert failed(run(rt, CommandKind.SIMULATED_TRANSFER, amount="0")) == "amount must not be zero"
    assert "finite" in failed(run(rt, CommandKind.LOCK_TO_VAULT, amount="NaN"))


def test_simulated_transfers_are_refused_outside_simulated_paper(db: Engine) -> None:
    live = Settings(trading_mode=TradingMode.LIVE, live_trading_confirmed=True)
    rt = runtime(db, sim_broker(), settings=live)
    assert rt.simulates_transfers is False
    assert "paper mode" in failed(run(rt, CommandKind.SIMULATED_TRANSFER, amount="5"))


def test_paper_on_a_real_broker_cannot_simulate_transfers(db: Engine) -> None:
    """``pnpm engine`` runs Alpaca paper: its cash is Alpaca's, so the dashboard hides the forms
    and the engine refuses the command (regression: the forms showed and always failed)."""
    rt = runtime(db, sim_broker())
    rt.broker = cast(Broker, object())  # any broker that isn't the simulated one
    assert rt.simulates_transfers is False
    rt.publish_state()
    state = rt.snapshots.get(STATE_KEY)
    assert state is not None
    assert state.payload["simulated_transfers"] is False
    assert "simulated broker" in failed(run(rt, CommandKind.SIMULATED_TRANSFER, amount="5"))


# ------------------------------------------------------------------ safety


@settings(max_examples=25, deadline=None)
@given(
    st.sampled_from(
        [CommandKind.REARM, CommandKind.RESET_RECONCILIATION, CommandKind.MOVE_TO_TRADING]
    )
)
def test_always_sensitive_commands_never_run_without_reauth(kind: CommandKind) -> None:
    db = make_db()
    seed(db)
    rt = runtime(db, sim_broker())
    rt.gate.kill("drill in progress")
    rt.gate.halt_reconciliation("drill")
    before = (rt.book.trading_capital, rt.gate.breakers.killed)
    assert failed(run(rt, kind, reason=REASON, amount="1")) == "re-authentication required"
    assert (rt.book.trading_capital, rt.gate.breakers.killed) == before
    assert rt.gate.breakers.reconciliation_halted


def test_results_are_audited_and_emitted_and_crashes_fail_cleanly(db: Engine) -> None:
    events = RecordingEvents()
    rt = runtime(db, sim_broker(), events=events)
    processor = rt.commands
    assert isinstance(processor, CommandProcessor)

    def boom(command: Command) -> dict[str, Any]:
        raise RuntimeError("bug")

    processor._handlers[CommandKind.PAUSE_BOT] = boom
    assert failed(run(rt, CommandKind.PAUSE_BOT, bot_id=BOT)) == "internal error: RuntimeError"
    kinds = [k for k, _ in events.events]
    assert "command_failed" in kinds
    payload = next(p for k, p in events.events if k == "command_failed")
    assert payload["bot_id"] == BOT
    audit = SqlAuditLog(db).page()
    assert audit[0].action == "command_failed"
    assert SqlAuditLog(db).verify().ok
    rt.commands = None
    rt.process_commands()  # nothing wired: no-op


def test_risk_profile_from_goals_and_override() -> None:
    assert risk_profile(None, None) == PRESETS[RiskLevel.MODERATE]
    assert (
        risk_profile({"risk_level": "aggressive"}, RiskLevel.CONSERVATIVE)
        == PRESETS[RiskLevel.CONSERVATIVE]
    )
    goals = risk_profile({"risk_level": "moderate", "max_drawdown": "0.10"}, None)
    assert goals.kill_drawdown == D("0.08")  # 80% of what you can stomach


def test_positions_report_cost_price_pnl_and_stop(rt: Runtime, broker: SimulatedBroker) -> None:
    fill_entry(rt, broker)
    (pos,) = positions(rt.oms.orders(), Feed("51000").latest_price)
    assert pos["bot_id"] == BOT
    assert pos["symbol"] == BTC.symbol
    assert pos["last_price"] == D(51_000)
    assert isinstance(pos["unrealized_pnl"], Decimal)
    assert pos["unrealized_pnl"] > 0
    assert pos["stop"] is not None
    (blind,) = positions(rt.oms.orders(), lambda ref: None)
    assert blind["unrealized_pnl"] is None


# ------------------------------------------------------------------ loss limits (spec 015)


def limits(**changed: str) -> dict[str, str]:
    base = {
        "stop_loss": "0.01",
        "risk_per_trade": "0.005",
        "daily_loss": "0.02",
        "max_loss": "0.10",
    }
    return {**base, **changed}


def losses(rt: Runtime) -> dict[str, Any]:
    state = rt.snapshots.get(STATE_KEY)
    assert state is not None
    (bot,) = state.payload["bots"]
    return cast(dict[str, Any], bot["losses"])


def test_tightening_a_limit_is_instant_and_loosening_needs_a_code(rt: Runtime, db: Engine) -> None:
    ok(run(rt, CommandKind.SET_LOSS_LIMITS, bot_id=BOT, limits=limits(stop_loss="0.005")))
    row = bot_row(db, BOT)
    assert row is not None
    assert row.stop_loss == D("0.005")
    loose = limits(max_loss="0.2")
    assert "re-auth" in failed(run(rt, CommandKind.SET_LOSS_LIMITS, bot_id=BOT, limits=loose))
    ok(run(rt, CommandKind.SET_LOSS_LIMITS, reauth=True, bot_id=BOT, limits=loose))
    bot = rt.gate.bot(BOT)
    assert bot is not None
    assert bot.limits is not None
    assert bot.limits.max_loss == D("0.2")
    for bad, why in (
        (limits(max_loss="0.31"), "at most 0.30"),
        ({"leverage": "2"}, "unknown limits: leverage"),
        ({"stop_loss": "x"}, "stop_loss must be a decimal"),
    ):
        command = run(rt, CommandKind.SET_LOSS_LIMITS, reauth=True, bot_id=BOT, limits=bad)
        assert why in failed(command)


def test_a_new_bot_stores_its_limits(rt: Runtime, db: Engine) -> None:
    new: dict[str, Any] = {
        "name": "n",
        "strategy": "pullback_mr",
        "asset_class": "crypto",
        "allocation": "0",
    }
    assert "re-auth" in failed(
        run(rt, CommandKind.CREATE_BOT, **new, limits=limits(daily_loss="0.05"))
    )
    ok(run(rt, CommandKind.CREATE_BOT, **new, limits=limits(daily_loss="0.01")))
    row = bot_row(db, "n")
    assert row is not None
    assert (row.daily_loss, row.max_loss) == (D("0.01"), D("0.10"))
    assert rt.gate.loss_block("n") is None  # checked at once


def test_a_bot_at_its_maximum_loss_halts_flattens_and_resumes_with_a_reason(db: Engine) -> None:
    broker, feed = sim_broker(), Feed()
    rt = runtime(db, broker, feed)
    rt.startup()
    fill_entry(rt, broker)
    assert losses(rt)["halted"] is False
    ok(run(rt, CommandKind.SET_LOSS_LIMITS, bot_id=BOT, limits=limits(max_loss="0.001")))
    feed.price = D(49_000)  # gapped below the stop
    rt.sync_orders()
    rt.sync_orders()
    broker.set_price("BTC/USD", D(49_000))
    rt.sync_orders()
    assert broker.positions() == {}
    rt.publish_state()
    assert losses(rt)["halted"] is True
    assert "maximum loss" in losses(rt)["blocked"]
    audit = SqlAuditLog(db)
    assert "bot_loss_limit" in [e.action for e in audit.page()]
    assert audit.verify().ok

    again = runtime(db, broker, feed)  # a restart doesn't forget
    again.startup()
    orders = len(again.oms.orders())
    again.crypto_cycle()
    assert len(again.oms.orders()) == orders
    assert failed(run(again, CommandKind.RESUME_BOT, bot_id=BOT)) == "reason is required"
    ok(run(again, CommandKind.RESUME_BOT, bot_id=BOT, reason="reviewed the trades"))
    assert again.gate.loss_block(BOT) is None


def test_a_dead_price_feed_blocks_entries_and_never_sells_on_an_old_close(db: Engine) -> None:
    broker, feed = sim_broker(), Feed()
    rt = runtime(db, broker, feed)
    rt.startup()
    fill_entry(rt, broker)
    held = broker.positions()
    feed.fail = True
    rt.sync_orders()
    rt.sync_orders()
    assert broker.positions() == held
    assert rt.gate.loss_block(BOT) == "a price is missing, so the loss is unknown"
    assert all(o.request.role is not OrderRole.EXIT for o in rt.oms.orders())


def test_a_waiting_proposal_cannot_be_approved_once_a_limit_is_hit(
    broker: SimulatedBroker,
) -> None:
    db = make_db()
    seed(db, autonomy=1)
    rt = runtime(db, broker)
    rt.startup()
    rt.crypto_cycle()
    (item,) = rt.queue.pending()
    rt.gate.set_loss_block(BOT, "daily loss limit reached")
    result = ok(run(rt, CommandKind.APPROVE_PROPOSAL, proposal_id=item.id))
    assert result == {"status": "failed", "detail": "daily loss limit reached"}
    assert rt.oms.orders() == []
    assert rt.gate.reservations() == ()


def test_deleting_a_bot_forgets_its_loss_state(rt: Runtime) -> None:
    ok(run(rt, CommandKind.PAUSE_BOT, bot_id=BOT))
    assert rt.losses.state(BOT) is not None
    ok(run(rt, CommandKind.DELETE_BOT, bot_id=BOT))
    assert rt.losses.state(BOT) is None
