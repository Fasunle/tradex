"""Trend/momentum rotation: weekly, hold the top-N by 12-1 momentum among assets in an uptrend."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from decimal import Decimal
from typing import ClassVar

from tradex_core.market import InstrumentRef
from tradex_quant import indicators as ind
from tradex_quant.strategy import Direction, MarketContext, Signal, stop_below


@dataclass(frozen=True, slots=True)
class TrendRotation:
    id: ClassVar[str] = "trend_rotation"
    top_n: int = 5
    trend_ma: int = 200
    lookback: int = 252
    skip: int = 21
    rebalance_weekday: int = 1  # Tuesday (UTC): Monday's daily stock bar is known by then
    atr_period: int = 14
    atr_stop: float = 3.0

    def generate(self, ctx: MarketContext) -> list[Signal]:
        if ctx.as_of.weekday() != self.rebalance_weekday:
            return []  # between rebalances: hold whatever we have
        candidates: list[tuple[float, InstrumentRef, Decimal | None]] = []
        out: list[Signal] = []
        for ref, s in ctx.series.items():
            c = s.close
            if len(c) <= self._history:
                continue
            mom = float(ind.momentum(c, self.lookback, self.skip)[-1])
            if c[-1] > ind.sma(c, self.trend_ma)[-1] and mom > 0:
                atr = float(ind.atr(s.high, s.low, c, self.atr_period)[-1])
                candidates.append((mom, ref, stop_below(float(c[-1]), self.atr_stop * atr)))
            else:
                out.append(self._flat(ref, "below trend or negative momentum"))
        candidates.sort(key=lambda x: x[0], reverse=True)
        for i, (mom, ref, stop) in enumerate(candidates):
            if i >= self.top_n:
                out.append(self._flat(ref, f"rank {i + 1}, outside top {self.top_n}"))
                continue
            out.append(
                Signal(
                    ref,
                    Direction.LONG,
                    1.0 - i / self.top_n,
                    f"rank {i + 1}: momentum {mom:.1%}",
                    self.id,
                    stop_hint=stop,
                )
            )
        return out

    def explain(self, ctx: MarketContext) -> dict[InstrumentRef, str]:
        if ctx.as_of.weekday() != self.rebalance_weekday:
            day = calendar.day_name[self.rebalance_weekday]
            return dict.fromkeys(ctx.series, f"it only trades on {day}s")
        short = {
            ref: f"needs more than {self._history} daily prices, has {len(s.close)}"
            for ref, s in ctx.series.items()
            if len(s.close) <= self._history
        }
        flat = {s.ref: s.reason for s in self.generate(ctx) if s.direction is Direction.FLAT}
        return short | flat

    @property
    def _history(self) -> int:
        return max(self.trend_ma, self.lookback)

    def _flat(self, ref: InstrumentRef, reason: str) -> Signal:
        return Signal(ref, Direction.FLAT, 0.0, reason, self.id)
