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
from decimal import Decimal

from sqlalchemy import Engine

from tradex_capital.book import CapitalBook
from tradex_core.clock import Clock
from tradex_core.market import AssetClass, InstrumentRef, InstrumentSpec
from tradex_core.settings import Settings
from tradex_db.bar_store import SqlBarStore
from tradex_db.research_store import SqlResearchStore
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
from tradex_execution.oms import EventSink, OrderManager
from tradex_execution.ratelimit import TokenBucket
from tradex_execution.reconcile import Reconciler
from tradex_execution.supervisor import BotSupervisor
from tradex_orchestrator.approvals import ApprovalQueue
from tradex_orchestrator.cycle import BotRun, TradingCycle
from tradex_quant.strategies import REGISTRY
from tradex_risk.bots import BotBook
from tradex_risk.engine import RiskEngine
from tradex_risk.gate import RiskGate
from tradex_risk.limits import PRESETS, RiskLevel

ORDERS_PER_MINUTE = 150  # Alpaca allows 200 requests/minute; stay well under it
CURRENCY = "USD"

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
    research: Callable[[], object] = lambda: None
    started: bool = field(default=False)

    def startup(self) -> None:
        self.oms.sync()
        self.queue.expire_all("restart")
        self.reconciler.run()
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
    risk_level: RiskLevel = RiskLevel.MODERATE,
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
    gate = RiskGate(
        RiskEngine(PRESETS[risk_level]),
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
    return Runtime(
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
        research=research,
    )
