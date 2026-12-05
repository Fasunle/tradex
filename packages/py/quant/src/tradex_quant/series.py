"""``PriceSeries``: one instrument's bars as float arrays for analytics, plus the exact bars.

Analytics use the float arrays (ADR 0002); fills and stops use ``bars`` (Decimal).
"""

from __future__ import annotations

import itertools
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

import numpy as np
import numpy.typing as npt

from tradex_core.market import AssetClass, Bar, InstrumentRef, Timeframe

FloatArray = npt.NDArray[np.float64]

_BARS_PER_YEAR = {
    (AssetClass.EQUITY, Timeframe.D1): 252,
    (AssetClass.EQUITY, Timeframe.H1): 252 * 7,  # ~6.5 regular-session hours, rounded up
    (AssetClass.EQUITY, Timeframe.M15): 252 * 26,
    (AssetClass.CRYPTO, Timeframe.D1): 365,
    (AssetClass.CRYPTO, Timeframe.H1): 365 * 24,
    (AssetClass.CRYPTO, Timeframe.M15): 365 * 96,
    (AssetClass.FX, Timeframe.D1): 260,
    (AssetClass.FX, Timeframe.H1): 260 * 24,
    (AssetClass.FX, Timeframe.M15): 260 * 96,
}


def bars_per_year(asset_class: AssetClass, timeframe: Timeframe) -> int:
    """Annualization factor: equities trade ~252 days a year, crypto every day, FX 5 days/week."""
    return _BARS_PER_YEAR[(asset_class, timeframe)]


@dataclass(frozen=True, slots=True, eq=False)
class PriceSeries:
    ref: InstrumentRef
    timeframe: Timeframe
    bars: tuple[Bar, ...]
    open: FloatArray
    high: FloatArray
    low: FloatArray
    close: FloatArray
    volume: FloatArray

    @classmethod
    def from_bars(
        cls, ref: InstrumentRef, timeframe: Timeframe, bars: Sequence[Bar]
    ) -> PriceSeries:
        ordered = tuple(sorted(bars, key=lambda b: b.ts))
        if any(a.ts == b.ts for a, b in itertools.pairwise(ordered)):
            raise ValueError(f"duplicate timestamps in {ref}")

        def col(name: str) -> FloatArray:
            return np.array([float(getattr(b, name)) for b in ordered], dtype=np.float64)

        return cls(
            ref,
            timeframe,
            ordered,
            col("open"),
            col("high"),
            col("low"),
            col("close"),
            col("volume"),
        )

    def __len__(self) -> int:
        return len(self.bars)

    def available_at(self, i: int) -> datetime:
        """When bar ``i`` is complete and known: its open time plus one step (conservative)."""
        return self.bars[i].ts + self.timeframe.step

    def known_count(self, moment: datetime) -> int:
        """Number of bars complete at ``moment`` (bars are sorted, so this is a prefix)."""
        lo, hi = 0, len(self.bars)
        while lo < hi:
            mid = (lo + hi) // 2
            if self.available_at(mid) <= moment:
                lo = mid + 1
            else:
                hi = mid
        return lo

    def head(self, n: int) -> PriceSeries:
        """The first ``n`` bars (what was known at that point). Arrays are views, not copies."""
        return PriceSeries(
            self.ref,
            self.timeframe,
            self.bars[:n],
            self.open[:n],
            self.high[:n],
            self.low[:n],
            self.close[:n],
            self.volume[:n],
        )

    @property
    def periods_per_year(self) -> int:
        return bars_per_year(self.ref.asset_class, self.timeframe)
