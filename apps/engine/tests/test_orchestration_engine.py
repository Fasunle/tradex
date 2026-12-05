"""Engine wiring for the orchestrator (spec 009): stores, events, scheduler, market view,
runtime and the ``run`` command, on in-memory SQLite with the simulated broker."""

import io
import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from tradex_capital.book import Approval, CapitalBook
from tradex_core.clock import FixedClock
from tradex_core.market import AssetClass, Bar, InstrumentRef, InstrumentSpec, Timeframe
from tradex_core.settings import Settings
from tradex_db.bar_store import SqlBarStore
from tradex_db.base import Base
from tradex_db.models import Bot as BotRow
from tradex_db.models import BotStatus
from tradex_db.research_store import SqlResearchStore
from tradex_engine import cli, engine_cli
from tradex_engine.cli import main
from tradex_engine.engine_cli import EngineDeps
from tradex_engine.events import FanOutEvents, LogEventSink, RedisEventSink
from tradex_engine.execution_store import SqlLedgerStore
from tradex_engine.execution_wiring import ExecutionConfigError
from tradex_engine.market_view import EquityTracker, StoreMarketView
from tradex_engine.orchestration_store import (
    DbReportSource,
    SqlApprovalStore,
    load_bots,
    report_view,
)
from tradex_engine.runtime import build_runtime
from tradex_engine.scheduler import guarded, register, schedule
from tradex_execution.broker import BrokerUnavailableError
from tradex_execution.model import KeyPermissions, OrderStatus
from tradex_execution.oms import InMemoryOrderStore
from tradex_execution.simulated import SimulatedBroker
from tradex_execution.testing import RecordingEvents
from tradex_orchestrator.approvals import PendingProposal, ProposalStatus
from tradex_orchestrator.autonomy import Autonomy
from tradex_orchestrator.fusion import ReportVerdict
from tradex_quant.regime import Regime

D = Decimal
TUESDAY = datetime(2026, 12, 8, 15, tzinfo=UTC)
BTC = InstrumentRef("BTC/USD", "alpaca", AssetClass.CRYPTO)
SPEC = InstrumentSpec(BTC, "USD", D("0.01"), D("0.0001"), None)


@pytest.fixture
def db() -> Engine:
    engine = create_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return engine


def seed(db: Engine, *, autonomy: int = 2, capital: str = "10000") -> None:
    bars = SqlBarStore(db)
    bars.ensure_instrument(BTC, SPEC)
    start = TUESDAY - timedelta(days=400)
    rows = []
    for i in range(400):
        close = D(30_000) + D(50) * i + (D(300) if i % 2 else D(0))
        rows.append(Bar(start + timedelta(days=i), close, close + 200, close - 200, close, D(1000)))
    bars.upsert_bars(BTC, Timeframe.D1, rows)
    with Session(db) as s, s.begin():
        s.add(
            BotRow(
                name="crypto-trend",
                strategy="trend_rotation",
                asset_class=AssetClass.CRYPTO,
                allocation=D(capital),
                allocation_currency="USD",
                max_open_positions=3,
                autonomy_level=autonomy,
                status=BotStatus.RUNNING,
                params={},
            )
        )
    book = CapitalBook("sim", "USD")
    book.deposit(D(capital), TUESDAY - timedelta(days=1))
    book.approve_to_trading(D(capital), TUESDAY - timedelta(days=1), Approval("me", True))
    SqlLedgerStore(db).save_new(book.ledger, "sim")


class Feed:
    def __init__(self, price: str = "50000", fail: bool = False) -> None:
        self.price = D(price)
        self.fail = fail

    def latest_price(self, ref: InstrumentRef) -> tuple[Decimal, datetime]:
        if self.fail:
            raise ConnectionError("feed down")
        return self.price, TUESDAY - timedelta(seconds=5)


def runtime(db: Engine, broker: SimulatedBroker, feed: Feed | None = None) -> Any:
    return build_runtime(
        db,
        Settings(),
        broker=broker,
        prices=feed or Feed(),
        clock=FixedClock(TUESDAY),
        events=RecordingEvents(),
    )


# ------------------------------------------------------------------ stores


def test_approval_store_roundtrip(db: Engine) -> None:
    store = SqlApprovalStore(db)
    item = PendingProposal(
        "res-1",
        "b1",
        BTC,
        D("0.05"),
        D(50_000),
        D(48_000),
        "rank 1",
        TUESDAY,
        TUESDAY + timedelta(hours=1),
    )
    store.put(item)
    assert store.get("res-1") == item
    assert [p.id for p in store.pending()] == ["res-1"]
    store.put(replace(item, status=ProposalStatus.REJECTED, decided_by="me", detail="no"))
    assert store.pending() == []
    assert store.get("res-1").decided_by == "me"  # type: ignore[union-attr]
    assert len(store.all()) == 1
    assert store.get("missing") is None


def test_reports_map_to_views_and_unknown_verdicts_are_ignored(db: Engine) -> None:
    reports = SqlResearchStore(db)
    reports.add(
        symbol="BTC/USD",
        as_of=TUESDAY - timedelta(hours=10),
        model="m",
        verdict="bullish",
        conviction=4,
        horizon_days=20,
        entry_price=None,
        cost_usd=D("0.5"),
        unverified_sources=0,
        payload={"red_flags": ["dilution"]},
    )
    view = DbReportSource(reports, FixedClock(TUESDAY)).latest("BTC/USD")
    assert view is not None
    assert view.verdict is ReportVerdict.BULLISH
    assert view.red_flags == 1
    assert DbReportSource(reports, FixedClock(TUESDAY)).latest("ETH/USD") is None
    stored = reports.latest("BTC/USD", TUESDAY - timedelta(days=1))
    assert stored is not None
    assert report_view(replace(stored, verdict="weird")) is None
    assert report_view(replace(stored, payload={})).red_flags == 0  # type: ignore[union-attr]


def test_bots_load_with_autonomy_and_pause_state(db: Engine) -> None:
    seed(db, autonomy=3)
    with Session(db) as s, s.begin():
        s.add(
            BotRow(
                name="old",
                strategy="pullback_mr",
                asset_class=AssetClass.EQUITY,
                allocation=D(1),
                allocation_currency="USD",
                status=BotStatus.HALTED,
            )
        )
        s.add(
            BotRow(
                name="paused",
                strategy="pullback_mr",
                asset_class=AssetClass.EQUITY,
                allocation=D(1),
                allocation_currency="USD",
                status=BotStatus.PAUSED,
                autonomy_level=0,
            )
        )
    bots = load_bots(db)
    assert [b.bot.id for b in bots] == ["crypto-trend", "paused"]
    assert bots[0].autonomy is Autonomy.L2  # L3 runs as L2 in v1
    assert bots[1].autonomy is Autonomy.L0
    assert bots[1].bot.paused


# ------------------------------------------------------------------ events


class FakeRedis:
    def __init__(self) -> None:
        self.rows: list[tuple[str, dict[str, str]]] = []
        self.fail = False

    def xadd(self, name: str, fields: Any, *, maxlen: int, approximate: bool) -> str:
        if self.fail:
            raise ConnectionError("redis down")
        self.rows.append((name, fields))
        return "1-0"


def test_redis_sink_degrades_and_recovers(caplog: pytest.LogCaptureFixture) -> None:
    client = FakeRedis()
    sink = RedisEventSink(client, lambda: TUESDAY)
    fan = FanOutEvents([LogEventSink(), sink])
    states = []
    with caplog.at_level(logging.INFO, logger="tradex.events"):
        for kind, fail in [("order_filled", False), ("a", True), ("b", True), ("c", False)]:
            client.fail = fail
            fan.emit(kind, {"qty": D(1)} if kind == "order_filled" else {})
            states.append(sink.down)
    assert states == [False, True, True, False]
    assert [r[1]["kind"] for r in client.rows] == ["order_filled", "c"]
    assert client.rows[0][1]["payload"] == '{"qty": "1"}'
    messages = [r.getMessage() for r in caplog.records]
    assert messages.count("event_stream_down") == 1
    assert "event_stream_recovered" in messages


# ------------------------------------------------------------------ scheduler


class FakeScheduler:
    def __init__(self) -> None:
        self.jobs: dict[str, dict[str, Any]] = {}
        self.started = False

    def add_job(self, func: Any, trigger: Any, **kw: Any) -> None:
        self.jobs[kw["id"]] = {"func": func, "trigger": trigger, **kw}

    def start(self) -> None:
        self.started = True


class Jobs:
    def __init__(self) -> None:
        self.ran: list[str] = []

    def __getattr__(self, name: str) -> Any:
        return lambda: self.ran.append(name)


def test_schedule_registers_every_job_without_overlap() -> None:
    sched, events, jobs = FakeScheduler(), RecordingEvents(), Jobs()
    register(sched, schedule(jobs), events)
    assert set(sched.jobs) == {
        "crypto_cycle",
        "equity_cycle",
        "sync_orders",
        "reconcile",
        "expire_approvals",
        "research_nightly",
        "daily_summary",
    }
    for job in sched.jobs.values():
        assert job["max_instances"] == 1
        assert job["coalesce"] is True
    assert "hour='9'" in str(sched.jobs["equity_cycle"]["trigger"])
    assert "minute='35'" in str(sched.jobs["equity_cycle"]["trigger"])
    sched.jobs["sync_orders"]["func"]()
    assert jobs.ran == ["sync_orders"]


def test_guarded_jobs_report_failures_instead_of_raising() -> None:
    events = RecordingEvents()

    def boom() -> None:
        raise RuntimeError("bad")

    guarded("x", boom, events)()
    assert events.events == [("job_failed", {"job": "x", "error": "RuntimeError: bad"})]


# ------------------------------------------------------------------ market view + runtime


def test_equity_tracker_marks() -> None:
    t = EquityTracker()
    m = t.marks(TUESDAY, D(100))
    assert (m.peak, m.day_start, m.week_start) == (D(100), D(100), D(100))
    m = t.marks(TUESDAY + timedelta(hours=1), D(90))
    assert (m.peak, m.day_start) == (D(100), D(100))
    m = t.marks(TUESDAY + timedelta(days=1), D(95))
    assert (m.day_start, m.week_start) == (D(95), D(100))
    m = t.marks(TUESDAY + timedelta(days=7), D(80))
    assert m.week_start == D(80)


def test_runtime_l2_cycle_places_a_protected_order(db: Engine) -> None:
    seed(db)
    broker = SimulatedBroker(clock=lambda: TUESDAY, cash=D(10_000))
    rt = runtime(db, broker)
    rt.startup()
    assert rt.book.trading_capital == D(10_000)
    rt.crypto_cycle()
    orders = rt.oms._store.orders()
    assert len(orders) == 1
    entry = orders[0]
    assert entry.request.ref == BTC
    assert entry.request.attach_stop is not None
    broker.set_price("BTC/USD", D(50_000))
    rt.sync_orders()
    filled = rt.oms._store.get(entry.client_order_id)
    assert filled is not None
    assert filled.status is OrderStatus.FILLED
    stops = [o for o in rt.oms._store.orders() if o.request.role.value == "stop"]
    assert len(stops) == 1  # crypto: the OMS placed the stop
    rt.reconcile()
    rt.expire_approvals()
    rt.equity_cycle()  # no equity bots: nothing happens
    rt.research_nightly()
    rt.daily_summary()
    summary = next(p for k, p in rt.events.inner.events if k == "daily_summary")
    assert summary["positions"] == {"BTC/USD": str(filled.filled_quantity)}


def test_runtime_l1_queues_and_restart_expires_pending(db: Engine) -> None:
    seed(db, autonomy=1)
    broker = SimulatedBroker(clock=lambda: TUESDAY, cash=D(10_000))
    rt = runtime(db, broker, Feed(fail=True))  # feed down: falls back to the last close
    rt.startup()
    rt.crypto_cycle()
    pending = rt.queue.pending()
    assert len(pending) == 1
    restarted = runtime(db, broker)
    restarted.startup()
    assert restarted.queue.pending() == []
    assert SqlApprovalStore(db).get(pending[0].id).detail == "restart"  # type: ignore[union-attr]


# ------------------------------------------------------------------ run command


def test_run_command_starts_the_scheduler(db: Engine) -> None:
    seed(db)
    sched = FakeScheduler()
    out = io.StringIO()
    deps = EngineDeps(
        broker=lambda: SimulatedBroker(clock=lambda: TUESDAY, cash=D(10_000)),
        prices=Feed,
        scheduler=lambda: sched,
        events=lambda settings, clock: RecordingEvents(),
    )
    code = main(
        ["run", "--benchmark", "BTC/USD"],
        engine_factory=lambda: db,
        out=out,
        clock=FixedClock(TUESDAY),
        engine_deps=deps,
    )
    assert code == 0
    assert sched.started
    assert "engine started (paper): 1 bot(s), trading capital 10000" in out.getvalue()
    assert len(sched.jobs) == 7


def test_run_refuses_unsafe_keys_and_missing_config(db: Engine) -> None:
    risky = SimulatedBroker(clock=lambda: TUESDAY, permissions=KeyPermissions(True, True, "x"))
    out = io.StringIO()
    deps = EngineDeps(broker=lambda: risky, scheduler=FakeScheduler)
    assert main(["run"], engine_factory=lambda: db, out=out, engine_deps=deps) == 1
    assert out.getvalue().startswith("refusing to start")

    def no_keys() -> SimulatedBroker:
        raise ExecutionConfigError("set keys")

    deps = EngineDeps(broker=no_keys, scheduler=FakeScheduler)
    assert main(["run"], engine_factory=lambda: db, out=io.StringIO(), engine_deps=deps) == 2
    down = SimulatedBroker(clock=lambda: TUESDAY, fail_next=[BrokerUnavailableError("x")])
    deps = EngineDeps(broker=lambda: down, scheduler=FakeScheduler)
    assert main(["run"], engine_factory=lambda: db, out=io.StringIO(), engine_deps=deps) == 1


def test_ctrl_c_stops_cleanly(db: Engine) -> None:
    seed(db)

    class Interrupting(FakeScheduler):
        def start(self) -> None:
            raise KeyboardInterrupt

    out = io.StringIO()
    deps = EngineDeps(
        broker=lambda: SimulatedBroker(clock=lambda: TUESDAY, cash=D(10_000)),
        prices=Feed,
        scheduler=Interrupting,
        events=lambda s, c: RecordingEvents(),
    )
    assert (
        main(
            ["run"], engine_factory=lambda: db, out=out, clock=FixedClock(TUESDAY), engine_deps=deps
        )
        == 0
    )
    assert out.getvalue().endswith("engine stopped\n")


def test_l1_approval_sends_with_a_fresh_price(db: Engine) -> None:
    seed(db, autonomy=1)
    broker = SimulatedBroker(clock=lambda: TUESDAY, cash=D(10_000))
    rt = runtime(db, broker)
    rt.startup()
    rt.crypto_cycle()
    (item,) = rt.queue.pending()
    done = rt.queue.approve(item.id, "me")
    assert done is not None
    assert done.status is ProposalStatus.APPROVED
    assert len(rt.oms._store.orders()) == 1


def market_view(db: Engine, feed: Feed, benchmark: InstrumentRef | None) -> StoreMarketView:
    bars = SqlBarStore(db)
    bars.list_instruments()  # loads the stored instruments, as the runtime's universe() does
    return StoreMarketView(
        bars,
        feed,
        FixedClock(TUESDAY),
        universe={"b": [BTC]},
        specs={BTC: SPEC},
        orders=InMemoryOrderStore(),
        broker=SimulatedBroker(clock=lambda: TUESDAY, cash=D(5)),
        trading_capital=lambda: D(5),
        benchmark=benchmark,
    )


def test_market_view_is_cautious_without_data(db: Engine) -> None:
    spy = InstrumentRef("SPY", "alpaca", AssetClass.EQUITY)
    view = market_view(db, Feed(fail=True), spy)
    context = view.context("b", TUESDAY)
    assert context.series == {}
    assert context.regime.regime is Regime.RISK_OFF  # no benchmark bars: cautious
    assert view.price(BTC) is None
    with pytest.raises(LookupError):
        view.market(BTC)
    assert view.portfolio().cash == D(5)


def test_market_view_uses_the_live_quote_time(db: Engine) -> None:
    seed(db)
    view = market_view(db, Feed(), BTC)
    info = view.market(BTC)
    assert info.last_price == D(50_000)
    assert info.last_price_at == TUESDAY - timedelta(seconds=5)
    assert view.context("b", TUESDAY).regime.regime is Regime.RISK_ON


def test_default_factories_do_not_connect() -> None:
    sched = engine_cli._blocking_scheduler()
    assert sched.__class__.__name__ == "BlockingScheduler"
    sink = engine_cli._redis_events(Settings(), FixedClock(TUESDAY))
    assert isinstance(sink, RedisEventSink)


def test_nightly_job_runs_the_research_sidecar(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def fake_main(argv: list[str], **_: Any) -> int:
        calls.append(argv)
        return 0

    monkeypatch.setattr(cli, "main", fake_main)
    cli._nightly(None, None)()
    assert calls == [["research-nightly"]]
