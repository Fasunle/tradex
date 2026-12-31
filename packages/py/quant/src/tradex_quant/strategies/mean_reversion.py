"""Pullback-in-uptrend mean reversion: buy short-term oversold (RSI(2)) assets above their
200-bar average; exit on reversion (close above the 5-bar average or RSI(2) high) or time."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from tradex_core.market import InstrumentRef
from tradex_quant import indicators as ind
from tradex_quant.series import PriceSeries
from tradex_quant.strategy import Direction, MarketContext, Signal, stop_below


@dataclass(frozen=True, slots=True)
class PullbackMeanReversion:
    id: ClassVar[str] = "pullback_mr"
    trend_ma: int = 200
    rsi_period: int = 2
    entry_rsi: float = 10.0
    exit_rsi: float = 70.0
    exit_ma: int = 5
    horizon_bars: int = 5
    atr_period: int = 14
    atr_stop: float = 2.5

    def generate(self, ctx: MarketContext) -> list[Signal]:
        out: list[Signal] = []
        for ref, s in ctx.series.items():
            c = s.close
            if len(c) <= self.trend_ma:
                continue
            r = self._rsi(s)
            if self._no_buy(s) is None:
                stop = stop_below(
                    float(c[-1]),
                    self.atr_stop * float(ind.atr(s.high, s.low, c, self.atr_period)[-1]),
                )
                out.append(
                    Signal(
                        ref,
                        Direction.LONG,
                        (self.entry_rsi - r) / self.entry_rsi,
                        f"RSI({self.rsi_period}) {r:.1f} in uptrend",
                        self.id,
                        horizon_bars=self.horizon_bars,
                        stop_hint=stop,
                    )
                )
            elif c[-1] > float(ind.sma(c, self.exit_ma)[-1]) or r > self.exit_rsi:
                out.append(Signal(ref, Direction.FLAT, 0.0, "reverted", self.id))
        return out

    def explain(self, ctx: MarketContext) -> dict[InstrumentRef, str]:
        return {ref: why for ref, s in ctx.series.items() if (why := self._no_buy(s)) is not None}

    def _rsi(self, s: PriceSeries) -> float:
        return float(ind.rsi(s.close, self.rsi_period)[-1])

    def _no_buy(self, s: PriceSeries) -> str | None:
        """Why this isn't a buy; None if it is. The only place the entry rule is written."""
        c = s.close
        if len(c) <= self.trend_ma:
            return f"needs more than {self.trend_ma} daily prices, has {len(c)}"
        if not c[-1] > float(ind.sma(c, self.trend_ma)[-1]):
            return f"not above its {self.trend_ma}-day average, so it doesn't buy"
        r = self._rsi(s)
        if not r < self.entry_rsi:
            return f"no dip: RSI({self.rsi_period}) is {r:.1f}, buys under {self.entry_rsi:g}"
        return None
