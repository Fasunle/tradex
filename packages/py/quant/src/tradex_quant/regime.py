"""Market regime: risk-on/off from the benchmark's trend and volatility (doc 02 §3.3)."""

from __future__ import annotations

import enum
import math
from dataclasses import dataclass

from tradex_quant import indicators as ind
from tradex_quant.series import PriceSeries


class Regime(enum.StrEnum):
    RISK_ON = "risk_on"
    RISK_OFF = "risk_off"


@dataclass(frozen=True, slots=True)
class RegimeState:
    regime: Regime
    exposure_multiplier: float
    reasons: tuple[str, ...]


RISK_ON = RegimeState(Regime.RISK_ON, 1.0, ("no regime filter",))


@dataclass(frozen=True, slots=True)
class RegimeModel:
    trend_ma: int = 200
    vol_window: int = 20
    max_vol: float = 0.35  # annualized; above this the market is stressed
    risk_off_multiplier: float = 0.5

    def evaluate(self, benchmark: PriceSeries) -> RegimeState:
        """Risk-off when the benchmark is below its MA or too volatile. Too little history counts
        as risk-off: an unknown regime is treated as the cautious one."""
        close = benchmark.close
        ma = ind.sma(close, self.trend_ma)[-1] if len(close) else math.nan
        vol = ind.realized_vol(close, self.vol_window, benchmark.periods_per_year)
        last_vol = float(vol[-1]) if len(vol) else math.nan
        if math.isnan(ma) or math.isnan(last_vol):
            return self._off(("not enough benchmark history",))
        reasons = []
        if close[-1] < ma:
            reasons.append(f"{benchmark.ref} below its {self.trend_ma}-bar average")
        if last_vol > self.max_vol:
            reasons.append(f"{benchmark.ref} volatility {last_vol:.0%} above {self.max_vol:.0%}")
        if reasons:
            return self._off(tuple(reasons))
        return RegimeState(Regime.RISK_ON, 1.0, (f"{benchmark.ref} in uptrend, calm",))

    def _off(self, reasons: tuple[str, ...]) -> RegimeState:
        return RegimeState(Regime.RISK_OFF, self.risk_off_multiplier, reasons)
