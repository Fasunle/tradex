"""Factor study (spec 005, doc 05 §2): which factors actually predict forward returns?

Every ``step`` days, each factor is computed from data known at that moment and compared with
the next ``horizon`` days' returns across instruments:

- **IC** (information coefficient): Spearman rank correlation between factor and forward return
  on one date. Mean IC > ~0.03 with a t-stat > 2 is a usable signal; around 0 is noise.
- **Quantile spread**: mean forward return of the top quantile minus the bottom quantile.

Floats throughout (statistics, ADR 0002). No lookahead: factors use ``head(known_count(t))``.
"""

from __future__ import annotations

import math
from collections.abc import Hashable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np

from tradex_quant.factors import (
    DEFAULT_WEIGHTS,
    FactorParams,
    composite_scores,
    percentile_ranks,
    raw_factors,
)
from tradex_quant.series import PriceSeries

MIN_CROSS_SECTION = 3
MIN_QUANTILES = 2  # a rank correlation over 2 names is always ±1: meaningless
COMPOSITE = "composite"


@dataclass(frozen=True, slots=True)
class FactorIC:
    factor: str
    periods: int
    mean_ic: float
    ic_std: float
    t_stat: float
    hit_rate: float  # share of periods with IC > 0
    spread: float  # mean (top quantile - bottom quantile) forward return
    quantile_returns: tuple[float, ...]  # mean forward return per quantile, bottom → top


def spearman(x: Sequence[float], y: Sequence[float]) -> float:
    """Rank correlation with average ranks for ties. NaN if fewer than 3 pairs or no variance."""
    if len(x) != len(y):
        raise ValueError("x and y must have the same length")
    if len(x) < MIN_CROSS_SECTION:
        return math.nan
    rx = percentile_ranks(dict(enumerate(x)))
    ry = percentile_ranks(dict(enumerate(y)))
    a = np.array([rx[i] for i in range(len(x))])
    b = np.array([ry[i] for i in range(len(y))])
    if a.std() == 0 or b.std() == 0:
        return math.nan
    return float(np.corrcoef(a, b)[0, 1])


def _quantiles(pairs: Sequence[tuple[float, float]], n: int) -> list[float]:
    """Mean forward return per factor quantile (bottom → top)."""
    ordered = sorted(pairs, key=lambda p: p[0])
    buckets = np.array_split(np.array([r for _, r in ordered]), n)
    return [float(b.mean()) for b in buckets]


def _forward_return(s: PriceSeries, t: datetime, horizon: timedelta) -> float:
    now, later = s.known_count(t), s.known_count(t + horizon)
    if now == 0 or later <= now or s.available_at(len(s) - 1) < t + horizon:
        return math.nan
    return float(s.close[later - 1] / s.close[now - 1] - 1.0)


def factor_study[K: Hashable](
    series: Mapping[K, PriceSeries],
    *,
    benchmark: PriceSeries | None = None,
    horizon_days: int = 21,
    step_days: int = 21,
    start: datetime | None = None,
    params: FactorParams | None = None,
    n_quantiles: int = 5,
) -> list[FactorIC]:
    """IC and quantile spread per factor (plus the composite score) over time."""
    if horizon_days < 1 or step_days < 1 or n_quantiles < MIN_QUANTILES:
        raise ValueError("horizon_days, step_days >= 1 and n_quantiles >= 2 required")
    live = {k: s for k, s in series.items() if len(s)}
    if not live:
        return []
    horizon, step = timedelta(days=horizon_days), timedelta(days=step_days)
    t = start or min(s.available_at(0) for s in live.values())
    end = max(s.available_at(len(s) - 1) for s in live.values()) - horizon
    names = [*DEFAULT_WEIGHTS, COMPOSITE]
    ics: dict[str, list[float]] = {n: [] for n in names}
    quant: dict[str, list[list[float]]] = {n: [] for n in names}
    while t <= end:
        raws: dict[K, dict[str, float]] = {}
        fwd: dict[K, float] = {}
        for k, s in live.items():
            n = s.known_count(t)
            r = _forward_return(s, t, horizon)
            if n == 0 or math.isnan(r):
                continue
            bench = benchmark.head(benchmark.known_count(t)) if benchmark is not None else None
            raws[k] = raw_factors(s.head(n), bench, params)
            fwd[k] = r
        comp = composite_scores(raws)
        for name in names:
            values = (
                {k: comp[k].composite for k in comp}
                if name == COMPOSITE
                else {k: raws[k][name] for k in raws if not math.isnan(raws[k][name])}
            )
            pairs = [(values[k], fwd[k]) for k in values]
            if len(pairs) < MIN_CROSS_SECTION:
                continue
            ic = spearman([p[0] for p in pairs], [p[1] for p in pairs])
            if not math.isnan(ic):
                ics[name].append(ic)
            quant[name].append(_quantiles(pairs, min(n_quantiles, len(pairs))))
        t += step
    return [_summary(name, ics[name], quant[name]) for name in names]


def _summary(name: str, ics: list[float], quantiles: list[list[float]]) -> FactorIC:
    n = len(ics)
    arr = np.array(ics)
    mean = float(arr.mean()) if n else math.nan
    std = float(arr.std(ddof=1)) if n > 1 else math.nan
    t_stat = mean / std * math.sqrt(n) if n > 1 and std > 0 else math.nan
    width = min((len(q) for q in quantiles), default=0)
    per_q = (
        tuple(float(np.mean([q[i] for q in quantiles if len(q) == width])) for i in range(width))
        if width
        else ()
    )
    spread = per_q[-1] - per_q[0] if len(per_q) > 1 else math.nan
    hit = sum(1 for v in ics if v > 0) / n if n else math.nan
    return FactorIC(name, n, mean, std, t_stat, hit, spread, per_q)


def format_factor_study(rows: Sequence[FactorIC]) -> str:
    """Markdown table, strongest mean IC first."""

    def key(r: FactorIC) -> float:
        return -r.mean_ic if math.isfinite(r.mean_ic) else math.inf

    def f(v: float, fmt: str) -> str:
        return format(v, fmt) if math.isfinite(v) else "n/a"

    lines = [
        "| factor | periods | mean IC | IC t-stat | hit rate | top-bottom spread |",
        "|---|---|---|---|---|---|",
    ]
    lines.extend(
        f"| {r.factor} | {r.periods} | {f(r.mean_ic, '+.3f')} | {f(r.t_stat, '+.2f')} "
        f"| {f(r.hit_rate, '.0%')} | {f(r.spread, '+.2%')} |"
        for r in sorted(rows, key=key)
    )
    return "\n".join(lines)
