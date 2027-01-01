"""The running engine (spec 009): everything the scheduler drives, built once at start-up.

Start-up order (restart safety, spec 008/009): re-query the broker for every open order, expire
approvals whose reservations died with the old process, take a reconciliation baseline. Only
then are the jobs scheduled. Paper only unless all live switches are on (``execution_wiring``).
"""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import Engine

from tradex_capital.book import CapitalBook
from tradex_core.clock import Clock
from tradex_core.market import AssetClass, InstrumentRef, InstrumentSpec
from tradex_core.settings import Settings
from tradex_db.audit_store import SqlAuditLog
from tradex_db.bar_store import SqlBarStore
from tradex_db.bot_marks_store import SqlBotMarkStore
from tradex_db.commands import SqlCommandStore
from tradex_db.equity_store import SqlEquityStore
from tradex_db.research_store import SqlResearchStore
from tradex_db.snapshot_store import SqlSnapshotStore
from tradex_engine.commands import CommandProcessor
from tradex_engine.events import AuditEvents, FanOutEvents
from tradex_engine.execution_store import SqlLedgerStore, SqlOrderStore, SqlTransferLog
from tradex_engine.execution_wiring import TransferRecorder
from tradex_engine.market_view import PriceFeed, StoreMarketView
from tradex_engine.orchestration_store import (
    BotConfig,
    DbReportSource,
    SqlApprovalStore,
    SqlDecisionLog,
    SqlLossStore,
    load_bots,
)
from tradex_engine.paper_test import PaperTest
from tradex_execution.broker import Broker
from tradex_execution.loss_guard import LossGuard
from tradex_execution.model import Order, OrderRole, Side
from tradex_execution.oms import EventSink, OrderManager
from tradex_execution.ratelimit import TokenBucket
from tradex_execution.reconcile import Reconciler
from tradex_execution.simulated import SimulatedBroker
from tradex_execution.supervisor import BotSupervisor
from tradex_orchestrator.approvals import ApprovalQueue
from tradex_orchestrator.cycle import BotRun, CycleResult, TradingCycle
from tradex_orchestrator.snapshot import holdings
from tradex_quant.strategies import REGISTRY
from tradex_risk.bots import Bot, BotBook
from tradex_risk.engine import RiskEngine
from tradex_risk.gate import RiskGate
from tradex_risk.limits import PRESETS, RiskLevel, RiskProfile, profile_from_goals

ORDERS_PER_MINUTE = 150  # Alpaca allows 200 requests/minute; stay well under it
CURRENCY = "USD"
STATE_KEY = "state"
NEW_YORK = ZoneInfo("America/New_York")
_SATURDAY = 5

log = logging.getLogger("tradex.runtime")


@dataclass
class Runtime:
    bots: list[BotConfig]
    cycle: TradingCycle
    losses: LossGuard
    oms: OrderManager
    queue: ApprovalQueue
    reconciler: Reconciler
    supervisor: BotSupervisor
    gate: RiskGate
    book: CapitalBook
    ledger: SqlLedgerStore
    events: EventSink
    db: Engine
    broker: Broker
    view: StoreMarketView
    specs: Mapping[InstrumentRef, InstrumentSpec]
    clock: Clock
    tests: PaperTest
    command_store: SqlCommandStore
    snapshots: SqlSnapshotStore
    equity: SqlEquityStore | None = None  # history for the dashboard chart (spec 011)
    marks: SqlBotMarkStore | None = None  # per-bot daily marks for health (spec 012 D2)
    paper: bool = True
    research: Callable[[], object] = lambda: None
    started: bool = field(default=False)
    commands: CommandProcessor | None = None
    _cycles: threading.Lock = field(default_factory=threading.Lock)  # one market check at a time

    def startup(self) -> None:
        self.oms.sync()
        self.queue.expire_all("restart")
        self.reconcile()  # also stores an opening balance, so a restart can't book it again
        self.tests.restore()  # its position needs watching too
        self.check_losses()  # before any job: bots stay blocked until their loss is known
        self.publish_state()
        self.started = True
        self.events.emit("engine_started", {"bots": [b.bot.id for b in self.bots]})

    def _runs(self, asset_class: AssetClass) -> dict[str, BotRun]:
        return {
            b.bot.id: BotRun(b.bot.id, REGISTRY[b.strategy](), b.autonomy)
            for b in self.bots
            if asset_class in b.bot.asset_classes and b.strategy in REGISTRY
        }

    def _cycle(self, asset_class: AssetClass) -> list[str]:
        with self._cycles:
            return list(self._run_all(self._runs(asset_class)))

    def _run_all(self, runs: Mapping[str, BotRun]) -> dict[str, CycleResult]:
        """The results of the bots that ran cleanly; the supervisor halts one that crashes."""
        results: dict[str, CycleResult] = {}

        def step(run: BotRun) -> Callable[[], Awaitable[None]]:
            async def go() -> None:
                results[run.bot_id] = self.cycle.run(run)

            return go

        asyncio.run(self.supervisor.run_cycle({b: step(r) for b, r in runs.items()}))
        return results

    def run_bot(self, bot_id: str) -> CycleResult:
        """One bot's normal market check, now (spec 016). ``ValueError`` says why it can't run."""
        config = next((b for b in self.bots if b.bot.id == bot_id), None)
        if config is None or config.strategy not in REGISTRY:
            raise ValueError(f"unknown bot or strategy: {bot_id!r}")
        if config.bot.paused or bot_id in self.supervisor.halted:
            raise ValueError("the bot is stopped: resume it first")
        if AssetClass.EQUITY in config.bot.asset_classes and not stocks_open(self.clock.now()):
            raise ValueError("US stocks trade 9:30 to 16:00 New York time, Monday to Friday")
        if not self._cycles.acquire(blocking=False):
            raise ValueError("a market check is already running: try again in a minute")
        try:
            run = BotRun(bot_id, REGISTRY[config.strategy](), config.autonomy)
            result = self._run_all({bot_id: run}).get(bot_id)
        finally:
            self._cycles.release()
        if result is None:
            raise ValueError(f"the check crashed: {self.supervisor.halted.get(bot_id)}")
        return result

    def reload_bots(self) -> None:
        """After a bot was added, changed or removed."""
        self.bots = load_bots(self.db)
        self.view.set_universe(universe(self.specs, self.bots))

    def crypto_cycle(self) -> None:
        self._cycle(AssetClass.CRYPTO)

    def equity_cycle(self) -> None:
        self._cycle(AssetClass.EQUITY)

    def sync_orders(self) -> None:
        self.oms.sync()
        self.check_losses()

    def check_losses(self) -> None:
        """Enforce every bot's own loss limits and stops (spec 015)."""
        test = self.tests.bot
        self.losses.check([*(b.bot for b in self.bots), *([test] if test else [])])

    def advance_test_trade(self) -> None:
        if not self.tests.active:
            return
        self.oms.sync()
        if self.tests.advance():
            self.publish_state()

    def reconcile(self) -> None:
        self.reconciler.run()
        self.ledger.save_new(self.book.ledger, self.book.venue)  # detected transfers

    def expire_approvals(self) -> None:
        self.queue.expire_due()

    def research_nightly(self) -> None:
        self.research()

    def process_commands(self) -> None:
        if self.commands is not None:
            self.commands.run()

    @property
    def simulates_transfers(self) -> bool:
        """Simulated deposits and withdrawals need paper mode on the simulated broker: only its
        cash is ours to change. Alpaca paper's cash belongs to Alpaca (``pnpm engine``)."""
        return self.paper and isinstance(self.broker, SimulatedBroker)

    def publish_state(self) -> None:
        """Write the state snapshot the API serves (it has no broker access of its own)."""
        portfolio = self.view.portfolio()
        breakers = self.gate.breakers
        now = self.clock.now()
        held = positions(self.oms.orders(), self.view.price)
        self.snapshots.put(
            STATE_KEY,
            {
                "mode": "paper" if self.paper else "live",
                "cash": portfolio.cash,
                "equity": portfolio.equity,
                "trading_capital": portfolio.trading_capital,
                "peak_equity": portfolio.peak_equity,
                "day_start_equity": portfolio.day_start_equity,
                "positions": held,
                "breakers": {
                    "killed": breakers.killed,
                    "halted": breakers.halted,
                    "reconciliation_halted": breakers.reconciliation_halted,
                    "entries_enabled": self.gate.entries_enabled,
                },
                "bots": [
                    {
                        "id": b.bot.id,
                        "strategy": b.strategy,
                        "autonomy": b.autonomy.value,
                        "paused": b.bot.paused,
                        "allocation": b.bot.allocation,
                        "crashed": self.supervisor.halted.get(b.bot.id),
                        "losses": self._losses(b.bot),
                    }
                    for b in self.bots
                ],
                "limits": _limits(self.gate.profile),  # health panel context (spec 012)
                "pending_approvals": len(self.queue.pending()),
                "strategies": sorted(REGISTRY),  # what a new bot may run (create-bot form)
                "simulated_transfers": self.simulates_transfers,  # capital page shows the forms
            },
            now,
        )
        if self.equity is not None:
            self.equity.record(
                now,
                equity=portfolio.equity,
                cash=portfolio.cash,
                trading_capital=portfolio.trading_capital,
            )
        if self.marks is not None:
            self._mark_bots(self.marks, now, held)
        # Tells open dashboard pages to reload the state (spec 012); the snapshot is the truth.
        self.events.emit("state_published", {"at": now.isoformat()})

    def _losses(self, bot: Bot) -> dict[str, object] | None:
        """Today's loss and the loss from the peak, next to what the bot may lose."""
        state = self.losses.state(bot.id)
        if state is None or bot.limits is None:
            return None
        return {
            "today": state.lost_today,
            "today_limit": bot.allocation * bot.limits.daily_loss,
            "from_peak": state.lost_from_peak,
            "from_peak_limit": bot.allocation * bot.limits.max_loss,
            "halted": state.halted,
            "blocked": self.gate.loss_block(bot.id),
        }

    def _mark_bots(
        self, marks: SqlBotMarkStore, now: datetime, held: Sequence[Mapping[str, object]]
    ) -> None:
        """Each bot's allocation and unrealized P&L for today; unknown if any price is missing."""
        for b in self.bots:
            mine = [p["unrealized_pnl"] for p in held if p["bot_id"] == b.bot.id]
            known = [v for v in mine if isinstance(v, Decimal)]
            marks.record(
                now,
                b.bot.id,
                allocation=b.bot.allocation,
                unrealized_pnl=sum(known, Decimal(0)) if len(known) == len(mine) else None,
            )

    def daily_summary(self) -> None:
        positions = self.oms.positions()
        self.events.emit(
            "daily_summary",
            {
                "positions": {s: str(q) for s, q in positions.items()},
                "pending_approvals": len(self.queue.pending()),
                "trading_capital": str(self.book.trading_capital),
                "halted_bots": dict(self.supervisor.halted),
            },
        )


def stocks_open(now: datetime) -> bool:
    """Regular US hours. Like the schedule, it doesn't know about holidays."""
    local = now.astimezone(NEW_YORK)
    return local.weekday() < _SATURDAY and time(9, 30) <= local.time() < time(16)


def trading_rules(bars: SqlBarStore) -> dict[InstrumentRef, InstrumentSpec]:
    """The stored instruments that can be traded."""
    return {ref: spec for ref in bars.list_instruments() if (spec := bars.instrument_spec(ref))}


def universe(
    specs: Mapping[InstrumentRef, InstrumentSpec], bots: Sequence[BotConfig]
) -> dict[str, list[InstrumentRef]]:
    """Each bot trades the instruments of its asset classes that have trading rules."""
    return {
        b.bot.id: sorted(
            (r for r in specs if r.asset_class in b.bot.asset_classes), key=lambda r: r.symbol
        )
        for b in bots
    }


def build_runtime(
    db: Engine,
    settings: Settings,
    *,
    broker: Broker,
    prices: PriceFeed,
    clock: Clock,
    events: EventSink,
    risk_level: RiskLevel | None = None,
    benchmark: InstrumentRef | None = None,
    limiter: TokenBucket | None = None,
    research: Callable[[], object] = lambda: None,
) -> Runtime:
    bots = load_bots(db)
    bars = SqlBarStore(db)
    specs = trading_rules(bars)
    ledger = SqlLedgerStore(db)
    book = CapitalBook(broker.venue, CURRENCY, ledger=ledger.load(broker.venue))
    sink = TransferRecorder(events, SqlTransferLog(db), broker.venue, CURRENCY, clock.now)
    snapshots = SqlSnapshotStore(db)
    gate = RiskGate(
        RiskEngine(risk_profile(snapshots.goals(), risk_level)),
        BotBook(book.trading_capital, tuple(b.bot for b in bots)),
        mode=settings.trading_mode,
        live_enabled=settings.risk_engine_live_enabled,
    )
    orders = SqlOrderStore(db)
    oms = OrderManager(
        broker,
        gate,
        orders,
        clock,
        sink,
        specs=specs,
        limiter=limiter or TokenBucket(ORDERS_PER_MINUTE),
        coin_fees_enabled=settings.books_coin_fees,
    )
    view = StoreMarketView(
        bars,
        prices,
        clock,
        universe=universe(specs, bots),
        specs=specs,
        orders=orders,
        broker=broker,
        trading_capital=lambda: book.trading_capital,
        benchmark=benchmark,
    )

    def last_price(ref: InstrumentRef) -> Decimal:
        quote = view.price(ref)
        if quote is None:
            raise LookupError(f"no price for {ref}")
        return quote[0]

    def live_price(ref: InstrumentRef) -> Decimal | None:
        quote = view.live_price(ref)  # never an old close: it could sell on yesterday's price
        return None if quote is None else quote[0]

    queue = ApprovalQueue(
        SqlApprovalStore(db),
        gate,
        oms,
        clock,
        sink,
        specs=specs,
        last_price=last_price,
        blocked=gate.entry_block,
    )
    audit = SqlAuditLog(db)
    losses = LossGuard(
        oms,
        gate,
        SqlLossStore(db),
        clock,
        FanOutEvents([sink, AuditEvents(audit.append, clock.now)]),
        specs=specs,
        price=live_price,
        reject_proposals=queue.reject_for_bot,
    )
    reports = DbReportSource(SqlResearchStore(db), clock)
    cycle = TradingCycle(
        gate,
        oms,
        queue,
        reports=reports,
        view=view,
        clock=clock,
        events=sink,
        specs=specs,
        journal=SqlDecisionLog(db),
    )
    lot_steps: Mapping[str, Decimal] = {r.symbol: s.lot_step for r, s in specs.items()}
    reconciler = Reconciler(oms, broker, gate, clock, sink, book=book, lot_steps=lot_steps)
    tests = PaperTest(
        gate,
        oms,
        queue,
        losses,
        broker,
        view,
        specs,
        snapshots,
        clock,
        FanOutEvents([sink, AuditEvents(audit.append, clock.now)]),
        paper=not settings.is_live,
    )
    runtime = Runtime(
        bots,
        cycle,
        losses,
        oms,
        queue,
        reconciler,
        BotSupervisor(sink),
        gate,
        book,
        ledger,
        sink,
        db=db,
        broker=broker,
        view=view,
        specs=specs,
        clock=clock,
        tests=tests,
        command_store=SqlCommandStore(db),
        snapshots=snapshots,
        equity=SqlEquityStore(db),
        marks=SqlBotMarkStore(db),
        paper=not settings.is_live,
        research=research,
    )
    runtime.commands = CommandProcessor(runtime, audit)
    return runtime


def _limits(profile: RiskProfile) -> dict[str, Decimal]:
    return {
        "daily_loss": profile.daily_loss,
        "weekly_loss": profile.weekly_loss,
        "cut_drawdown": profile.cut_drawdown,
        "kill_drawdown": profile.kill_drawdown,
    }


def risk_profile(goals: Mapping[str, object] | None, level: RiskLevel | None) -> RiskProfile:
    """An explicit ``--risk-level`` wins; else your stored goals (doc 04); else moderate.
    Goals go through ``profile_from_goals``, which keeps every value inside the hard caps."""
    if level is not None or not goals:
        return PRESETS[level or RiskLevel.MODERATE]
    return profile_from_goals(
        RiskLevel(str(goals["risk_level"])), Decimal(str(goals["max_drawdown"]))
    )


def positions(
    orders: Sequence[Order], price: Callable[[InstrumentRef], tuple[Decimal, datetime] | None]
) -> list[dict[str, object]]:
    """Open positions per bot and instrument: quantity, average cost (a fee taken in the coin
    makes the rest cost more, like the API's analytics), last price,
    unrealized P&L and the working stop, from our own orders."""
    bought: dict[tuple[str, InstrumentRef], tuple[Decimal, Decimal]] = {}
    stops: dict[tuple[str, InstrumentRef], Decimal] = {}
    for order in orders:
        key = (order.request.bot_id, order.request.ref)
        if order.request.side is Side.BUY and order.filled_quantity:
            qty, notional = bought.get(key, (Decimal(0), Decimal(0)))
            bought[key] = (qty + order.held_quantity, notional + order.notional_filled)
        if order.request.role is OrderRole.STOP and order.is_open:
            stops[key] = order.request.stop_price or order.request.limit_price
        if order.request.attach_stop is not None and key not in stops:
            stops[key] = order.request.attach_stop
    out: list[dict[str, object]] = []
    for (bot_id, ref), qty in sorted(holdings(orders).items(), key=lambda kv: kv[0][1].symbol):
        buy_qty, notional = bought.get((bot_id, ref), (qty, Decimal(0)))
        avg = notional / buy_qty if buy_qty else Decimal(0)
        quote = price(ref)
        last = quote[0] if quote is not None else None
        out.append(
            {
                "bot_id": bot_id,
                "symbol": ref.symbol,
                "venue": ref.venue,
                "asset_class": ref.asset_class.value,
                "quantity": qty,
                "average_price": avg,
                "last_price": last,
                "unrealized_pnl": None if last is None else (last - avg) * qty,
                "stop": stops.get((bot_id, ref)),
            }
        )
    return out
