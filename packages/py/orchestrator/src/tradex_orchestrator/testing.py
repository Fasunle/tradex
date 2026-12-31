"""Test doubles: a scripted strategy, static research, and a full paper world.

``PaperWorld`` wires the real ``RiskGate`` (moderate preset), the real OMS on a
``SimulatedBroker``, the approval queue and a ``TradingCycle`` — the same objects production
uses, with only the broker and the market data replaced. Not used in production.
"""

from __future__ import annotations

import itertools
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from tradex_core.market import InstrumentRef, InstrumentSpec
from tradex_core.settings import TradingMode
from tradex_execution.oms import InMemoryOrderStore, OrderManager
from tradex_execution.simulated import SimulatedBroker
from tradex_execution.testing import COIN, SPECS, STOCK, T0, RecordingEvents, StepClock
from tradex_orchestrator.approvals import ApprovalQueue, InMemoryApprovalStore
from tradex_orchestrator.autonomy import Autonomy
from tradex_orchestrator.cycle import BotRun, TradingCycle
from tradex_orchestrator.fusion import ReportVerdict, ReportView
from tradex_orchestrator.journal import DecisionRecord
from tradex_orchestrator.snapshot import EquityMarks, snapshot
from tradex_quant.regime import RISK_ON, RegimeState
from tradex_quant.series import PriceSeries
from tradex_quant.strategy import Direction, MarketContext, Signal
from tradex_risk.bots import Bot, BotBook
from tradex_risk.engine import RiskEngine
from tradex_risk.gate import RiskGate
from tradex_risk.limits import PRESETS, RiskLevel
from tradex_risk.model import MarketInfo, Portfolio

__all__ = ["COIN", "STOCK", "T0", "PaperWorld", "ScriptedStrategy", "StaticReports", "report"]


def signal(
    ref: InstrumentRef = STOCK,
    *,
    direction: Direction = Direction.LONG,
    strength: float = 1.0,
    stop: str | None = "95",
) -> Signal:
    return Signal(
        ref,
        direction,
        strength,
        "test signal",
        "scripted",
        stop_hint=Decimal(stop) if stop else None,
    )


def report(
    symbol: str = "AAPL",
    verdict: ReportVerdict = ReportVerdict.BULLISH,
    *,
    conviction: int = 4,
    red_flags: int = 0,
    as_of: datetime = T0,
    horizon_days: int = 20,
) -> ReportView:
    return ReportView(symbol, verdict, conviction, red_flags, as_of, horizon_days)


@dataclass
class ScriptedStrategy:
    """Returns ``signals`` (or raises ``error``) on every call."""

    signals: list[Signal] = field(default_factory=list)
    error: Exception | None = None
    id: str = "scripted"

    def generate(self, ctx: MarketContext) -> list[Signal]:
        if self.error is not None:
            raise self.error
        return list(self.signals)


@dataclass
class StaticReports:
    reports: dict[str, ReportView] = field(default_factory=dict)

    def latest(self, symbol: str) -> ReportView | None:
        return self.reports.get(symbol)


@dataclass
class SimView:
    """Market data from the simulated broker's prices; portfolio from our own orders."""

    world: PaperWorld
    regime: RegimeState = RISK_ON
    series: Mapping[InstrumentRef, PriceSeries] = field(default_factory=dict)

    def context(self, bot_id: str, as_of: datetime) -> MarketContext:
        return MarketContext(as_of, self.series, self.regime)

    def market(self, ref: InstrumentRef) -> MarketInfo:
        now = self.world.clock.now()
        return MarketInfo(
            spec=self.world.specs.get(ref),
            last_price=self.world.prices[ref],
            last_price_at=now,
            now=now,
            annual_volatility=0.10,
            avg_dollar_volume=Decimal(1_000_000_000),
        )

    def portfolio(self) -> Portfolio:
        start = Decimal(100_000)
        return snapshot(
            self.world.store.orders(),
            cash=self.world.broker.cash,
            prices=self.world.prices,
            trading_capital=start,
            marks=EquityMarks(start, start, start),
            specs=self.world.specs,
        )


class RecordingLog:
    """A decision journal in memory; ``error`` makes every write fail."""

    def __init__(self) -> None:
        self.records: list[DecisionRecord] = []
        self.error: Exception | None = None

    def record(self, decision: DecisionRecord) -> None:
        if self.error is not None:
            raise self.error
        self.records.append(decision)


class PaperWorld:
    def __init__(self, *bots: str, capital: Decimal = Decimal(100_000)) -> None:
        self.clock = StepClock()
        self.events = RecordingEvents()
        self.specs: Mapping[InstrumentRef, InstrumentSpec] = SPECS
        self.prices: dict[InstrumentRef, Decimal] = {STOCK: Decimal(100), COIN: Decimal(50_000)}
        self.broker = SimulatedBroker(clock=self.clock, cash=capital)
        ids = itertools.count(1)
        self.book = BotBook(
            capital,
            tuple(
                Bot(
                    b,
                    "scripted",
                    frozenset({STOCK.asset_class, COIN.asset_class}),
                    capital / len(bots or ("b1",)),
                    5,
                )
                for b in (bots or ("b1",))
            ),
        )
        self.gate = RiskGate(
            RiskEngine(PRESETS[RiskLevel.MODERATE]),
            self.book,
            mode=TradingMode.PAPER,
            id_factory=lambda: f"res-{next(ids)}",
        )
        self.store = InMemoryOrderStore()
        self.oms = OrderManager(
            self.broker,
            self.gate,
            self.store,
            self.clock,
            self.events,
            specs=self.specs,
            sleep=lambda s: None,
        )
        self.approvals = InMemoryApprovalStore()
        self.queue = ApprovalQueue(
            self.approvals,
            self.gate,
            self.oms,
            self.clock,
            self.events,
            specs=self.specs,
            last_price=lambda ref: self.prices[ref],
        )
        self.reports = StaticReports()
        self.view = SimView(self)
        self.journal = RecordingLog()
        self.cycle = TradingCycle(
            self.gate,
            self.oms,
            self.queue,
            reports=self.reports,
            view=self.view,
            clock=self.clock,
            events=self.events,
            specs=self.specs,
            journal=self.journal,
        )

    def move(self, ref: InstrumentRef, price: str) -> None:
        """Move the market and let the broker fill crossing orders."""
        self.prices[ref] = Decimal(price)
        self.broker.set_price(ref.symbol, Decimal(price))

    def bot(self, autonomy: Autonomy, *signals: Signal, bot_id: str = "b1") -> BotRun:
        return BotRun(bot_id, ScriptedStrategy(list(signals)), autonomy)
