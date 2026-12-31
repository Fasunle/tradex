"""Inputs and outputs of the risk engine: proposals, portfolio snapshot, market info, decisions.

Everything here is an exact amount (``Decimal``) except volatility, which is a statistic (float,
ADR 0002).
"""

from __future__ import annotations

import enum
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from tradex_core.market import AssetClass, InstrumentRef, InstrumentSpec

CRYPTO_CLUSTER = "crypto"  # all crypto counts as one correlated cluster (spec 004, out of scope)


def default_cluster(ref: InstrumentRef) -> str:
    """Cluster used when none is configured: all crypto together, each equity on its own."""
    return CRYPTO_CLUSTER if ref.asset_class is AssetClass.CRYPTO else f"single:{ref.symbol}"


class Intent(enum.StrEnum):
    ENTRY = "entry"  # opens or adds to a position: risk-increasing, every check applies
    EXIT = "exit"  # reduces or closes a position: always allowed


class LlmVerdict(enum.StrEnum):
    CONFIRM = "confirm"
    DOWNSIZE = "downsize"
    VETO = "veto"


LLM_FACTORS: Mapping[LlmVerdict, Decimal] = {
    LlmVerdict.CONFIRM: Decimal(1),
    LlmVerdict.DOWNSIZE: Decimal("0.5"),
    LlmVerdict.VETO: Decimal(0),
}


@dataclass(frozen=True, slots=True)
class Proposal:
    """A bot wants to trade. The engine decides whether and how much."""

    bot_id: str
    ref: InstrumentRef
    intent: Intent
    entry_price: Decimal  # estimate (latest price or limit); the fill comes later
    stop: Decimal | None = None  # protective stop (required for entries, long-only)
    strength: Decimal = Decimal(1)  # quant conviction 0..1
    llm_verdict: LlmVerdict = LlmVerdict.CONFIRM  # the LLM can only reduce size
    regime_multiplier: Decimal = Decimal(1)  # 0..1, e.g. 0.5 when risk-off
    cluster: str | None = None  # correlated group; default_cluster() when None
    exit_quantity: Decimal | None = None  # exits only; None = the whole position

    def __post_init__(self) -> None:
        if not self.bot_id:
            raise ValueError("bot_id is required")
        if not (self.entry_price.is_finite() and self.entry_price > 0):
            raise ValueError("entry_price must be positive")
        for name in ("strength", "regime_multiplier"):
            value: Decimal = getattr(self, name)
            if not (value.is_finite() and 0 <= value <= 1):
                raise ValueError(f"{name} must be within 0..1")
        if self.stop is not None and not (self.stop.is_finite() and self.stop > 0):
            raise ValueError("stop must be positive")
        if self.exit_quantity is not None and not (
            self.exit_quantity.is_finite() and self.exit_quantity > 0
        ):
            raise ValueError("exit_quantity must be positive")

    @property
    def cluster_key(self) -> str:
        return self.cluster or default_cluster(self.ref)


@dataclass(frozen=True, slots=True)
class Holding:
    """One open position, valued at the latest price."""

    bot_id: str
    ref: InstrumentRef
    quantity: Decimal
    market_value: Decimal
    cluster: str | None = None
    tradable: bool = True  # False: too small to sell. Still exposure, but not a position.

    @property
    def cluster_key(self) -> str:
        return self.cluster or default_cluster(self.ref)


@dataclass(frozen=True, slots=True)
class Reservation:
    """Exposure and cash held by the gate for an approved order that hasn't filled yet."""

    id: str
    bot_id: str
    ref: InstrumentRef
    cluster: str
    notional: Decimal  # quantity x entry estimate
    quantity: Decimal


@dataclass(frozen=True, slots=True)
class Portfolio:
    """Account state the engine sees. Provided by the OMS (live/paper) or the simulator.

    ``equity`` is the trading bucket's equity (cash + positions, excluding the vault).
    ``trading_capital`` is the capital cap you approved (doc 09).
    """

    equity: Decimal
    cash: Decimal
    trading_capital: Decimal
    peak_equity: Decimal
    day_start_equity: Decimal
    week_start_equity: Decimal
    holdings: tuple[Holding, ...] = ()
    open_order_refs: frozenset[InstrumentRef] = frozenset()
    orders_today: int = 0

    def __post_init__(self) -> None:
        for name in ("equity", "cash", "trading_capital"):
            value: Decimal = getattr(self, name)
            if not (value.is_finite() and value >= 0):
                raise ValueError(f"{name} must be a non-negative amount")
        for name in ("peak_equity", "day_start_equity", "week_start_equity"):
            value = getattr(self, name)
            if not (value.is_finite() and value > 0):
                raise ValueError(f"{name} must be positive")
        if self.orders_today < 0:
            raise ValueError("orders_today must be >= 0")

    @property
    def risk_capital(self) -> Decimal:
        """Base for % limits: never more than the capital you approved (vault excluded)."""
        return min(self.equity, self.trading_capital)


@dataclass(frozen=True, slots=True)
class MarketInfo:
    """What the engine knows about the instrument right now."""

    spec: InstrumentSpec | None  # venue trading rules; None = unknown → entries rejected
    last_price: Decimal
    last_price_at: datetime
    now: datetime
    annual_volatility: float | None = None  # realized; None = unknown → entries rejected
    avg_dollar_volume: Decimal | None = None  # 20-day; None = unknown → entries rejected

    def __post_init__(self) -> None:
        if not (self.last_price.is_finite() and self.last_price > 0):
            raise ValueError("last_price must be positive")
        if self.last_price_at.tzinfo is None or self.now.tzinfo is None:
            raise ValueError("timestamps must be timezone-aware")
        vol = self.annual_volatility
        if vol is not None and not (math.isfinite(vol) and vol >= 0):
            raise ValueError("annual_volatility must be a finite, non-negative number")


@dataclass(frozen=True, slots=True)
class CheckResult:
    name: str
    passed: bool
    detail: str


@dataclass(frozen=True, slots=True)
class Decision:
    """The engine's answer. ``quantity`` is 0 whenever ``approved`` is False."""

    approved: bool
    quantity: Decimal
    stop: Decimal | None
    checks: tuple[CheckResult, ...]
    limits: Mapping[str, Decimal] = field(default_factory=dict)  # quantity allowed by each limit
    binding_limit: str | None = None
    kill_triggered: bool = False  # caller must flatten everything and halt
    reservation_id: str | None = None

    @property
    def failed(self) -> tuple[CheckResult, ...]:
        return tuple(c for c in self.checks if not c.passed)

    @property
    def reason(self) -> str:
        bad = self.failed
        if bad:
            return "; ".join(f"{c.name}: {c.detail}" for c in bad)
        return "approved" if self.approved else "rejected"
