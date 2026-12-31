"""Market conditions at the moment of a decision, for the trade journal (spec 019).

Computed from the bars the strategy saw, so nothing later can leak in. Floats (statistics,
ADR 0002); ``None`` when there isn't enough history.
"""

from __future__ import annotations

import math

import numpy as np

from tradex_quant import indicators as ind
from tradex_quant.series import FloatArray, PriceSeries


def _last(values: FloatArray) -> float:
    return float(values[-1])


def _over(value: float, base: float) -> float:
    return value / base - 1 if base > 0 else math.nan


def market_facts(s: PriceSeries) -> dict[str, float | None]:
    """Returns, trend, dip, volatility and volume at the last bar. Fractions: 0.05 = 5%."""
    c = s.close
    if len(c) == 0:
        return {}
    price = _last(c)
    facts = {
        "return_1": _last(ind.pct_return(c, 1)),
        "return_5": _last(ind.pct_return(c, 5)),
        "return_20": _last(ind.pct_return(c, 20)),
        "return_60": _last(ind.pct_return(c, 60)),
        "above_sma_20": _over(price, _last(ind.sma(c, 20))),
        "above_sma_50": _over(price, _last(ind.sma(c, 50))),
        "above_sma_200": _over(price, _last(ind.sma(c, 200))),
        "from_high_20": _over(price, float(np.max(s.high[-20:]))),
        "rsi_2": _last(ind.rsi(c, 2)),
        "rsi_14": _last(ind.rsi(c, 14)),
        "atr_14": _last(ind.atr(s.high, s.low, c, 14)) / price if price > 0 else math.nan,
        "volatility_20": _last(ind.realized_vol(c, 20, s.periods_per_year)),
        "volume_ratio_20": _over(_last(s.volume), float(np.mean(s.volume[-20:]))) + 1,
    }
    return {k: round(v, 6) if math.isfinite(v) else None for k, v in facts.items()}


__all__ = ["market_facts"]
