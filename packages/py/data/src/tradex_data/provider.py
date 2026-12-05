"""Provider interfaces and errors. Adapters implement these; the ingestor depends only on them."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from tradex_core.market import Bar, InstrumentRef, InstrumentSpec, Timeframe


class DataError(Exception):
    """Base class for data-layer failures."""


class ProviderError(DataError):
    """The vendor answered with an error or an unexpected payload."""


class RateLimitedError(ProviderError):
    """The vendor kept rate-limiting us after all retries."""


class ConfigurationError(DataError):
    """A required key or setting is missing."""


class BarProvider(Protocol):
    """Source of historical bars for one venue."""

    venue: str

    def fetch_bars(
        self, ref: InstrumentRef, timeframe: Timeframe, start: datetime, end: datetime
    ) -> list[Bar]:
        """Bars with ``start <= ts < end``, oldest first."""
        ...

    def instrument_spec(self, ref: InstrumentRef) -> InstrumentSpec:
        """Tick size, lot step and minimum notional at this venue."""
        ...
