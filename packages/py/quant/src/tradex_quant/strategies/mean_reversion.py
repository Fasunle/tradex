"""Pullback-in-uptrend mean reversion: buy short-term oversold (RSI(2)) assets above their
200-bar average; exit on reversion (close above the 5-bar average or RSI(2) high) or time."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from tradex_quant import indicators as ind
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
            r = float(ind.rsi(c, self.rsi_period)[-1])
            trend = float(ind.sma(c, self.trend_ma)[-1])
            if c[-1] > trend and r < self.entry_rsi:
                stop = stop_below(
                    float(c[-1]),
                    self.atr_stop * float(ind.atr(s.high, s.low, c, self.atr_period)[-1]),
                )
                strength = (self.entry_rsi - r) / self.entry_rsi
                out.append(
                    Signal(
                        ref,
                        Direction.LONG,
                        strength,
                        f"RSI({self.rsi_period}) {r:.1f} in uptrend",
                        self.id,
                        horizon_bars=self.horizon_bars,
                        stop_hint=stop,
                    )
                )
            elif c[-1] > float(ind.sma(c, self.exit_ma)[-1]) or r > self.exit_rsi:
                out.append(Signal(ref, Direction.FLAT, 0.0, "reverted", self.id))
        return out
