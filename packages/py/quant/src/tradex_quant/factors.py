"""Price-based factor scores (doc 05 §2): raw values per instrument, cross-sectional ranks.

Fundamentals factors (earnings, quality, value) wait for a fundamentals source; their weights
are left out and the remaining weights renormalized.
"""

from __future__ import annotations

import math
from collections.abc import Hashable, Mapping
from dataclasses import dataclass, field

import numpy as np

from tradex_quant import indicators as ind
from tradex_quant.series import FloatArray, PriceSeries

DEFAULT_WEIGHTS: Mapping[str, float] = {
    "momentum": 0.25,
    "trend": 0.15,
    "relative_strength": 0.15,
    "vol_adjusted": 0.10,
    "volume": 0.05,
}
MAX_RISK_PENALTY = 20.0  # points subtracted for the most volatile names (doc 05: -5 to -20)


@dataclass(frozen=True, slots=True)
class FactorParams:
    momentum_lookback: int = 252
    momentum_skip: int = 21
    rs_window: int = 126
    vol_window: int = 90
    volume_window: int = 20


@dataclass(frozen=True, slots=True)
class FactorScore:
    composite: float
    ranks: dict[str, float] = field(default_factory=dict)
    penalty: float = 0.0


def _last(x: FloatArray) -> float:
    return float(x[-1]) if len(x) else math.nan


def raw_factors(
    series: PriceSeries, benchmark: PriceSeries | None = None, params: FactorParams | None = None
) -> dict[str, float]:
    """Factor values at the last bar of ``series``. NaN when there isn't enough history."""
    p = params or FactorParams()
    c = series.close
    ppy = series.periods_per_year
    trend_parts = [
        _last(c / ind.sma(c, 50) - 1.0) if len(c) else math.nan,
        _last(c / ind.sma(c, 200) - 1.0) if len(c) else math.nan,
        _last(ind.ma_slope(c, 200, 20)),
    ]
    ret = _last(ind.pct_return(c, p.rs_window))
    bench_ret = _last(ind.pct_return(benchmark.close, p.rs_window)) if benchmark else 0.0
    vol = _last(ind.realized_vol(c, p.vol_window, ppy))
    return {
        "momentum": _last(ind.momentum(c, p.momentum_lookback, p.momentum_skip)),
        "trend": math.nan if any(math.isnan(v) for v in trend_parts) else sum(trend_parts) / 3,
        "relative_strength": ret - bench_ret,
        "vol_adjusted": ret / vol if vol and not math.isnan(vol) else math.nan,
        "volume": _volume_accumulation(series, p.volume_window),
        "volatility": vol,
    }


def _volume_accumulation(series: PriceSeries, n: int) -> float:
    """Share of the last ``n`` bars' volume traded on up bars, centred on 0 (-0.5..+0.5)."""
    if len(series) <= n:
        return math.nan
    change = np.diff(series.close[-(n + 1) :])
    vol = series.volume[-n:]
    total = float(vol.sum())
    if total == 0:
        return 0.0
    return float(vol[change > 0].sum()) / total - 0.5


def percentile_ranks[K: Hashable](values: Mapping[K, float]) -> dict[K, float]:
    """Cross-sectional percentile rank 0..100 (ties share the average rank). NaN is skipped."""
    valid = [(k, v) for k, v in values.items() if not math.isnan(v)]
    if not valid:
        return {}
    if len(valid) == 1:
        return {valid[0][0]: 50.0}
    ordered = sorted(valid, key=lambda kv: kv[1])
    ranks: dict[K, float] = {}
    i = 0
    while i < len(ordered):
        j = i
        while j + 1 < len(ordered) and ordered[j + 1][1] == ordered[i][1]:
            j += 1
        avg = (i + j) / 2
        for k in range(i, j + 1):
            ranks[ordered[k][0]] = avg / (len(ordered) - 1) * 100.0
        i = j + 1
    return ranks


def composite_scores[K: Hashable](
    raws: Mapping[K, Mapping[str, float]], weights: Mapping[str, float] = DEFAULT_WEIGHTS
) -> dict[K, FactorScore]:
    """Weighted average of factor ranks, minus a volatility penalty for the top quintile."""
    ranks = {f: percentile_ranks({k: r.get(f, math.nan) for k, r in raws.items()}) for f in weights}
    vol_ranks = percentile_ranks({k: r.get("volatility", math.nan) for k, r in raws.items()})
    scores: dict[K, FactorScore] = {}
    for key in raws:
        mine = {f: ranks[f][key] for f in weights if key in ranks[f]}
        if not mine:
            continue
        total_w = sum(weights[f] for f in mine)
        composite = sum(weights[f] * mine[f] for f in mine) / total_w
        penalty = MAX_RISK_PENALTY * max(0.0, (vol_ranks.get(key, 0.0) - 80.0) / 20.0)
        scores[key] = FactorScore(composite - penalty, mine, penalty)
    return scores
