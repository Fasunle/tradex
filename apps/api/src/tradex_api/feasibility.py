"""Goal feasibility for the wizard (doc 04 §1, spec 011 D2/D3).

The Monte Carlo itself is ``tradex_risk.feasibility`` (pure maths; the only risk module the API
may import besides the preset limits). This module picks what it resamples:

1. the out-of-sample daily returns of the last ``pnpm walkforward`` run (engine snapshot), or
2. the benchmark's daily closes from ``bars``, clearly labelled as a proxy.

Statistics are floats (ADR 0002); the seed is fixed, so the same goal gives the same answer.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from itertools import pairwise
from typing import Final

from tradex_api.context import ApiContext
from tradex_core.market import AssetClass, Timeframe
from tradex_db.bar_store import SqlBarStore
from tradex_risk.feasibility import FeasibilityReport, Goal, assess

STRATEGY_RETURNS_KEY: Final = "strategy_returns"  # tradex_engine.validation_job
MAX_HORIZON_YEARS: Final = 15  # keeps one request's simulation small (paths x days)
PATHS: Final = 1_000
MIN_RETURNS: Final = 20
_HISTORY_START: Final = datetime(2000, 1, 1, tzinfo=UTC)
_PERIODS: Final = {AssetClass.CRYPTO: 365}  # bars per year; everything else trades ~252 days
_STOCK_PERIODS: Final = 252


class NoHistoryError(LookupError):
    """Neither walk-forward returns nor enough benchmark bars are stored."""


@dataclass(frozen=True, slots=True)
class Source:
    kind: str  # "strategy_returns" | "benchmark_proxy"
    label: str
    start: str
    end: str
    returns: list[float]
    periods_per_year: int


def _strategy(ctx: ApiContext) -> Source | None:
    snap = ctx.snapshots.get(STRATEGY_RETURNS_KEY)
    if snap is None:
        return None
    p = snap.payload
    returns = [float(r) for r in p.get("returns", [])]
    if len(returns) < MIN_RETURNS:
        return None
    level = f" at {p['risk_level']} risk" if p.get("risk_level") else ""
    return Source(
        "strategy_returns",
        f"walk-forward out-of-sample returns: {p.get('strategy', '?')}{level}",
        str(p.get("start", "")),
        str(p.get("end", "")),
        returns,
        int(p.get("periods_per_year", _STOCK_PERIODS)),
    )


def _benchmark(ctx: ApiContext) -> Source | None:
    store = SqlBarStore(ctx.db)
    symbol = ctx.api.benchmark.upper()
    ref = next((r for r in store.list_instruments() if r.symbol == symbol), None)
    if ref is None:
        return None
    end = ctx.clock.now() + timedelta(days=1)
    bars = store.read_bars(ref, Timeframe.D1, _HISTORY_START, end)
    closes = [b.close for b in bars if b.close > 0]
    if len(closes) <= MIN_RETURNS:
        return None
    returns = [float(b / a - 1) for a, b in pairwise(closes)]
    return Source(
        "benchmark_proxy",
        f"proxy: {symbol} history (no strategy results yet; run pnpm walkforward)",
        bars[0].ts.isoformat(),
        bars[-1].ts.isoformat(),
        returns,
        _PERIODS.get(ref.asset_class, _STOCK_PERIODS),
    )


def source(ctx: ApiContext) -> Source:
    """What the Monte Carlo resamples.

    Raises:
        NoHistoryError: when nothing usable is stored.
    """
    found = _strategy(ctx) or _benchmark(ctx)
    if found is None:
        raise NoHistoryError(
            "not enough history for a feasibility estimate: run pnpm walkforward "
            f"(or pnpm backfill for {ctx.api.benchmark})"
        )
    return found


def estimate(
    ctx: ApiContext, target: Decimal, horizon_years: Decimal, max_drawdown: Decimal
) -> tuple[FeasibilityReport, Source]:
    """Run the Monte Carlo for one goal (raises ``NoHistoryError``)."""
    src = source(ctx)
    goal = Goal(float(target), float(horizon_years), float(max_drawdown))
    report = assess(src.returns, goal, periods_per_year=src.periods_per_year, paths=PATHS)
    return report, src


__all__ = [
    "MAX_HORIZON_YEARS",
    "STRATEGY_RETURNS_KEY",
    "NoHistoryError",
    "Source",
    "estimate",
    "source",
]
