"""The research scorecard (doc 05 §4): does the research actually work?

Each stored report has an entry reference price. For 5/20/60 trading bars after the report we
compute the asset's return and its excess over the benchmark, then aggregate by verdict and
conviction: hit rate (bullish → beat the benchmark, bearish/avoid → lagged it) and average excess
return. Statistics are floats (ADR 0002). Horizons that haven't elapsed yet are ``None``.
"""

from __future__ import annotations

import bisect
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

HORIZONS = (5, 20, 60)
Closes = Sequence[tuple[datetime, Decimal]]  # ascending by time


@dataclass(frozen=True, slots=True)
class ReportRef:
    symbol: str
    as_of: datetime
    verdict: str
    conviction: int
    entry_price: Decimal


@dataclass(frozen=True, slots=True)
class ScoredReport:
    ref: ReportRef
    returns: Mapping[int, float | None]
    excess: Mapping[int, float | None]


@dataclass(frozen=True, slots=True)
class ScorecardRow:
    verdict: str
    conviction: int
    reports: int
    hit_rate: Mapping[int, float | None]
    avg_excess: Mapping[int, float | None]
    scored: Mapping[int, int]


def forward_return(closes: Closes, start: datetime, entry: Decimal, bars: int) -> float | None:
    """Return from ``entry`` to the close ``bars`` bars after the first bar after ``start``."""
    if entry <= 0:
        return None
    times = [t for t, _ in closes]
    i = bisect.bisect_right(times, start) + bars - 1
    if i >= len(closes):
        return None
    return float(closes[i][1] / entry) - 1.0


def _benchmark_return(closes: Closes, start: datetime, bars: int) -> float | None:
    times = [t for t, _ in closes]
    i0 = bisect.bisect_right(times, start) - 1
    if i0 < 0:
        return None
    return forward_return(closes, start, closes[i0][1], bars)


def score_reports(
    reports: Sequence[ReportRef],
    closes: Mapping[str, Closes],
    benchmark: Closes | None,
    horizons: Sequence[int] = HORIZONS,
) -> list[ScoredReport]:
    out = []
    for ref in reports:
        series = closes.get(ref.symbol, ())
        rets: dict[int, float | None] = {}
        excess: dict[int, float | None] = {}
        for h in horizons:
            r = forward_return(series, ref.as_of, ref.entry_price, h)
            b = _benchmark_return(benchmark, ref.as_of, h) if benchmark else 0.0
            rets[h] = r
            excess[h] = None if r is None or b is None else r - b
        out.append(ScoredReport(ref, rets, excess))
    return out


def _hit(verdict: str, excess: float) -> bool | None:
    if verdict == "bullish":
        return excess > 0
    if verdict in {"bearish", "avoid"}:
        return excess < 0
    return None  # neutral makes no directional call


def summarize(
    scored: Sequence[ScoredReport], horizons: Sequence[int] = HORIZONS
) -> list[ScorecardRow]:
    groups: dict[tuple[str, int], list[ScoredReport]] = {}
    for s in scored:
        groups.setdefault((s.ref.verdict, s.ref.conviction), []).append(s)
    rows = []
    for (verdict, conviction), items in sorted(groups.items()):
        hit_rate: dict[int, float | None] = {}
        avg: dict[int, float | None] = {}
        counts: dict[int, int] = {}
        for h in horizons:
            values = [x for s in items if (x := s.excess[h]) is not None]
            hits = [hit for x in values if (hit := _hit(verdict, x)) is not None]
            counts[h] = len(values)
            avg[h] = sum(values) / len(values) if values else None
            hit_rate[h] = sum(hits) / len(hits) if hits else None
        rows.append(ScorecardRow(verdict, conviction, len(items), hit_rate, avg, counts))
    return rows
