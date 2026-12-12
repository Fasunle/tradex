"""The running engine (spec 009): everything the scheduler drives, built once at start-up.

Start-up order (restart safety, spec 008/009): re-query the broker for every open order, expire
approvals whose reservations died with the old process, take a reconciliation baseline. Only
then are the jobs scheduled. Paper only unless all live switches are on (``execution_wiring``).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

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
from tradex_engine.execution_store import SqlLedgerStore, SqlOrderStore, SqlTransferLog
from tradex_engine.execution_wiring import TransferRecorder
from tradex_engine.market_view import PriceFeed, StoreMarketView
from tradex_engine.orchestration_store import (
    BotConfig,
    DbReportSource,
    SqlApprovalStore,
    load_bots,
)
from tradex_execution.broker import Broker
from tradex_execution.model import Order, OrderRole, Side
from tradex_execution.oms import EventSink, OrderManager
from tradex_execution.ratelimit import TokenBucket
from tradex_execution.reconcile import Reconciler
from tradex_execution.simulated import SimulatedBroker
from tradex_execution.supervisor import BotSupervisor
from tradex_orchestrator.approvals import ApprovalQueue
from tradex_orchestrator.cycle import BotRun, TradingCycle
from tradex_orchestrator.snapshot import holdings
from tradex_quant.strategies import REGISTRY
from tradex_risk.bots import BotBook
from tradex_risk.engine import RiskEngine
from tradex_risk.gate import RiskGate
from tradex_risk.limits import PRESETS, RiskLevel, RiskProfile, profile_from_goals

ORDERS_PER_MINUTE = 150  # Alpaca allows 200 requests/minute; stay well under it
CURRENCY = "USD"
STATE_KEY = "state"

log = logging.getLogger("tradex.runtime")


@dataclass
class Runtime:
    bots: list[BotConfig]
    cycle: TradingCycle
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
    command_store: SqlCommandStore
    snapshots: SqlSnapshotStore
    equity: SqlEquityStore | None = None  # history for the dashboard chart (spec 011)
    marks: SqlBotMarkStore | None = None  # per-bot daily marks for health (spec 012 D2)
    paper: bool = True
    research: Callable[[], object] = lambda: None
    started: bool = field(default=False)
    commands: CommandProcessor | None = None

    def startup(self) -> None:
        self.oms.sync()
        self.queue.expire_all("restart")
        self.reconciler.run()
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
        runs = self._runs(asset_class)

        def step(run: BotRun) -> Callable[[], Awaitable[None]]:
            async def go() -> None:
                self.cycle.run(run)

            return go

        return asyncio.run(self.supervisor.run_cycle({b: step(r) for b, r in runs.items()}))

    def crypto_cycle(self) -> None:
        self._cycle(AssetClass.CRYPTO)

    def equity_cycle(self) -> None:
        self._cycle(AssetClass.EQUITY)

    def sync_orders(self) -> None:
        self.oms.sync()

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
            self._mark_bots(now, held)
        # Tells open dashboard pages to reload the state (spec 012); the snapshot is the truth.
        self.events.emit("state_published", {"at": now.isoformat()})

    def _mark_bots(self, now: datetime, held: Sequence[Mapping[str, object]]) -> None:
        """Each bot's allocation and unrealized P&L for today; unknown if any price is missing."""
        assert self.marks is not None  # noqa: S101  (checked by the caller)
        for b in self.bots:
            mine = [p["unrealized_pnl"] for p in held if p["bot_id"] == b.bot.id]
            known = [v for v in mine if isinstance(v, Decimal)]
            self.marks.record(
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


def universe(
    bars: SqlBarStore, bots: Sequence[BotConfig]
) -> tuple[dict[str, list[InstrumentRef]], dict[InstrumentRef, InstrumentSpec]]:
    """Each bot trades the stored instruments of its asset classes that have trading rules."""
    specs = {ref: spec for ref in bars.list_instruments() if (spec := bars.instrument_spec(ref))}
    per_bot = {
        b.bot.id: sorted(
            (r for r in specs if r.asset_class in b.bot.asset_classes), key=lambda r: r.symbol
        )
        for b in bots
    }
    return per_bot, specs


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
    per_bot, specs = universe(bars, bots)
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
    )
    view = StoreMarketView(
        bars,
        prices,
        clock,
        universe=per_bot,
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

    queue = ApprovalQueue(
        SqlApprovalStore(db), gate, oms, clock, sink, specs=specs, last_price=last_price
    )
    reports = DbReportSource(SqlResearchStore(db), clock)
    cycle = TradingCycle(
        gate, oms, queue, reports=reports, view=view, clock=clock, events=sink, specs=specs
    )
    lot_steps: Mapping[str, Decimal] = {r.symbol: s.lot_step for r, s in specs.items()}
    reconciler = Reconciler(oms, broker, gate, clock, sink, book=book, lot_steps=lot_steps)
    runtime = Runtime(
        bots,
        cycle,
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
        command_store=SqlCommandStore(db),
        snapshots=snapshots,
        equity=SqlEquityStore(db),
        marks=SqlBotMarkStore(db),
        paper=not settings.is_live,
        research=research,
    )
    runtime.commands = CommandProcessor(runtime, SqlAuditLog(db))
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
    """Open positions per bot and instrument: quantity, average cost, last price, unrealized
    P&L and the working stop, from our own orders."""
    bought: dict[tuple[str, InstrumentRef], tuple[Decimal, Decimal]] = {}
    stops: dict[tuple[str, InstrumentRef], Decimal] = {}
    for order in orders:
        key = (order.request.bot_id, order.request.ref)
        if order.request.side is Side.BUY and order.filled_quantity:
            qty, notional = bought.get(key, (Decimal(0), Decimal(0)))
            bought[key] = (qty + order.filled_quantity, notional + order.notional_filled)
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
