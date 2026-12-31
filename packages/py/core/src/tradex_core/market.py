"""Market-data domain types shared by data providers, storage and strategies.

Structural validation only (types, finiteness, UTC). Whether a bar makes *market* sense
(high >= low, positive prices, ...) is checked by the data-quality rules in ``tradex_data.qa``,
so bad vendor data is reported instead of crashing ingestion.
"""

from __future__ import annotations

import enum
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from tradex_core.money import round_down_to_step, to_decimal

_SYMBOL_MAX = 32
_VENUE_MAX = 32
_CURRENCY_RE = re.compile(r"^[A-Z][A-Z0-9]{2,9}$")


class AssetClass(enum.StrEnum):
    EQUITY = "equity"
    CRYPTO = "crypto"
    FX = "fx"


class Timeframe(enum.StrEnum):
    M15 = "15m"
    H1 = "1h"
    D1 = "1d"

    @property
    def step(self) -> timedelta:
        return _STEPS[self]


_STEPS = {
    Timeframe.M15: timedelta(minutes=15),
    Timeframe.H1: timedelta(hours=1),
    Timeframe.D1: timedelta(days=1),
}


@dataclass(frozen=True, slots=True)
class InstrumentRef:
    """Identifies an instrument at a venue, e.g. ``alpaca:AAPL`` or ``alpaca:BTC/USD``."""

    symbol: str
    venue: str
    asset_class: AssetClass

    def __post_init__(self) -> None:
        symbol = self.symbol.strip().upper()
        venue = self.venue.strip().lower()
        if not symbol or len(symbol) > _SYMBOL_MAX:
            raise ValueError(f"invalid symbol: {self.symbol!r}")
        if not venue or len(venue) > _VENUE_MAX:
            raise ValueError(f"invalid venue: {self.venue!r}")
        object.__setattr__(self, "symbol", symbol)
        object.__setattr__(self, "venue", venue)

    def __str__(self) -> str:
        return f"{self.venue}:{self.symbol}"


@dataclass(frozen=True, slots=True)
class InstrumentSpec:
    """Trading rules of an instrument at its venue (used for rounding toward less risk)."""

    ref: InstrumentRef
    quote_currency: str
    tick_size: Decimal
    lot_step: Decimal
    min_notional: Decimal | None
    min_qty: Decimal | None = None  # smallest order quantity the venue accepts, if it has one

    def __post_init__(self) -> None:
        if not _CURRENCY_RE.match(self.quote_currency.upper()):
            raise ValueError(f"invalid quote currency: {self.quote_currency!r}")
        object.__setattr__(self, "quote_currency", self.quote_currency.upper())
        for name in ("tick_size", "lot_step"):
            value = to_decimal(getattr(self, name), name)
            if value <= 0:
                raise ValueError(f"{name} must be positive")
            object.__setattr__(self, name, value)
        for name in ("min_notional", "min_qty"):
            if getattr(self, name) is not None:
                value = to_decimal(getattr(self, name), name)
                if value <= 0:
                    raise ValueError(f"{name} must be positive")
                object.__setattr__(self, name, value)

    def sellable(self, quantity: Decimal) -> Decimal:
        """What an order can sell of ``quantity``: whole lots, or 0 if the venue refuses so few."""
        lots = round_down_to_step(quantity, self.lot_step)
        return Decimal(0) if lots <= 0 or lots < (self.min_qty or 0) else lots


@dataclass(frozen=True, slots=True)
class Bar:
    """One OHLCV bar. ``ts`` is the bar's open time in UTC."""

    ts: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal

    def __post_init__(self) -> None:
        if self.ts.tzinfo is None:
            raise ValueError("bar timestamp must be timezone-aware")
        object.__setattr__(self, "ts", self.ts.astimezone(UTC))
        for name in ("open", "high", "low", "close", "volume"):
            object.__setattr__(self, name, to_decimal(getattr(self, name), name))
