"""Strategy interface (doc 02 §3.3): strategies return signals, never orders.

The same strategy object runs in backtests, paper and live trading; only the context source
changes. Long-only in v1.
"""

from __future__ import annotations

import enum
import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Protocol, runtime_checkable

from tradex_core.market import InstrumentRef
from tradex_quant.regime import RISK_ON, RegimeState
from tradex_quant.series import PriceSeries


class Direction(enum.StrEnum):
    LONG = "long"  # want to hold
    FLAT = "flat"  # want no position (exit if held)


@dataclass(frozen=True, slots=True)
class Signal:
    ref: InstrumentRef
    direction: Direction
    strength: float  # 0..1, how strongly the strategy wants this
    reason: str
    strategy_id: str
    horizon_bars: int | None = None  # exit after this many bars if still open
    stop_hint: Decimal | None = None  # suggested protective stop; the risk engine decides

    def __post_init__(self) -> None:
        if not 0.0 <= self.strength <= 1.0 or math.isnan(self.strength):
            raise ValueError("strength must be within 0..1")
        if self.horizon_bars is not None and self.horizon_bars < 1:
            raise ValueError("horizon_bars must be >= 1")
        if self.stop_hint is not None and self.stop_hint <= 0:
            raise ValueError("stop_hint must be positive")


@dataclass(frozen=True, slots=True)
class MarketContext:
    """What a strategy may see: only bars complete at ``as_of``."""

    as_of: datetime
    series: Mapping[InstrumentRef, PriceSeries]
    regime: RegimeState = RISK_ON


class Strategy(Protocol):
    @property
    def id(self) -> str:
        """Stable identifier, e.g. ``trend_rotation`` (strategies define it as a class constant)."""
        ...

    def generate(self, ctx: MarketContext) -> list[Signal]: ...


@runtime_checkable
class Explains(Protocol):
    """A strategy that can say why it doesn't buy (shown by "Run now", spec 016)."""

    def explain(self, ctx: MarketContext) -> dict[InstrumentRef, str]:
        """Every instrument without a buy signal, and why."""
        ...


def stop_below(price: float, distance: float) -> Decimal | None:
    """ATR-style stop hint as an exact amount (ADR 0002 boundary); None if not positive."""
    level = price - distance
    if math.isnan(level) or level <= 0:
        return None
    return Decimal(str(round(level, 8)))
