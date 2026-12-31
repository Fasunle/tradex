"""Day 5 validation jobs (spec 005): walk-forward report and factor study, as markdown."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from itertools import pairwise
from typing import Any

from tradex_backtest.metrics import Metrics
from tradex_backtest.robustness import format_heatmap, heatmap
from tradex_backtest.simulator import EquityPoint
from tradex_backtest.walkforward import WalkForwardConfig, WalkForwardResult, walk_forward
from tradex_core.market import InstrumentRef, Timeframe
from tradex_db.bar_store import SqlBarStore
from tradex_engine.backtest_job import backtest_config, load_required, make_sizer
from tradex_quant.analysis import FactorIC, factor_study, format_factor_study
from tradex_quant.strategies import REGISTRY
from tradex_risk.limits import LossLimits, RiskLevel

# Small grids on purpose: every extra combination is another chance to overfit.
DEFAULT_GRIDS: Mapping[str, Mapping[str, Sequence[Any]]] = {
    "trend_rotation": {
        "top_n": (1, 2, 3),
        "trend_ma": (100, 150, 200),
        "atr_stop": (2.0, 3.0, 4.0),
    },
    "pullback_mr": {
        "entry_rsi": (5.0, 10.0, 15.0),
        "exit_rsi": (60.0, 70.0, 80.0),
        "horizon_bars": (3, 5, 10),
    },
}
HEATMAP_AXES: Mapping[str, tuple[str, str]] = {
    "trend_rotation": ("trend_ma", "top_n"),
    "pullback_mr": ("entry_rsi", "horizon_bars"),
}


@dataclass(frozen=True, slots=True)
class WalkForwardRequest:
    strategy_id: str
    refs: Sequence[InstrumentRef]
    timeframe: Timeframe
    first: datetime  # first train decision; earlier bars are warm-up
    cash: Decimal
    max_positions: int
    benchmark: InstrumentRef | None
    risk_level: RiskLevel | None
    wf: WalkForwardConfig
    limits: LossLimits | None = field(default_factory=LossLimits)  # like a new bot; None = off


def run_walk_forward(store: SqlBarStore, req: WalkForwardRequest) -> WalkForwardResult:
    series = load_required(store, req.refs, req.timeframe)
    config = backtest_config(
        store, series, cash=req.cash, benchmark=req.benchmark, start=None, limits=req.limits
    )
    return walk_forward(
        REGISTRY[req.strategy_id],
        DEFAULT_GRIDS[req.strategy_id],
        series,
        config,
        wf=req.wf,
        sizer_factory=lambda: make_sizer(req.risk_level, req.max_positions, req.limits),
        first=req.first,
    )


def _pct(v: float) -> str:
    return f"{v:+.1%}" if math.isfinite(v) else "n/a"


def _num(v: float) -> str:
    return f"{v:.2f}" if math.isfinite(v) else "n/a"


def format_walk_forward(res: WalkForwardResult, sizing: str) -> str:
    m = res.metrics
    obj = res.objective
    lines = [
        f"# Walk-forward: {res.strategy_id}",
        "",
        f"Sizing: {sizing}. Objective: {obj}. Folds: {len(res.folds)}. "
        "Each fold tunes on its train window and is judged on the next, unseen test window.",
        "",
        "## Out-of-sample (stitched test windows)",
        "",
        "| total return | CAGR | Sharpe | max drawdown | trades | win rate | turnover | costs |",
        "|---|---|---|---|---|---|---|---|",
        f"| {_pct(m.total_return)} | {_pct(m.cagr)} | {_num(m.sharpe)} | {_pct(m.max_drawdown)} "
        f"| {m.trades} | {m.win_rate:.0%} | {m.turnover:.1f}x/yr | {m.costs:.2f} |",
        "",
        f"In-sample {obj} (chosen params, mean): {_num(res.in_sample_score)} · "
        f"out-of-sample: {_num(res.out_of_sample_score)}. A big drop means the tuning mostly "
        "fitted noise.",
        "",
        "## Folds",
        "",
        "| # | train | test | params | train score | test return | test Sharpe | test max DD "
        "| trades |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for f in res.folds:
        params = ", ".join(f"{k}={v}" for k, v in f.params.items())
        lines.append(
            f"| {f.index} | {f.train_start.date()} → {f.train_end.date()} "
            f"| {f.test_start.date()} → {f.test_end.date()} | {params} | {_num(f.train_score)} "
            f"| {_pct(f.test.total_return)} | {_num(f.test.sharpe)} "
            f"| {_pct(f.test.max_drawdown)} | {f.test.trades} |"
        )
    lines += ["", "## Parameter stability (times chosen)", ""]
    for name, counts in res.param_counts().items():
        lines.append(f"- {name}: " + ", ".join(f"{v} x{n}" for v, n in sorted(counts.items())))
    axes = HEATMAP_AXES.get(res.strategy_id)
    if axes:
        rows = [r for f in res.folds for r in f.train_rows]
        lines += [
            "",
            f"## Robustness: train {obj} averaged over folds and other parameters",
            "",
            format_heatmap(heatmap(rows, axes[0], axes[1], obj)),
        ]
    return "\n".join(lines) + "\n"


@dataclass(frozen=True, slots=True)
class FactorRequest:
    refs: Sequence[InstrumentRef]
    timeframe: Timeframe
    benchmark: InstrumentRef | None
    horizon_days: int
    step_days: int
    start: datetime | None


def run_factor_study(store: SqlBarStore, req: FactorRequest) -> tuple[list[FactorIC], int]:
    """Factor rows and the number of instruments with bars (benchmark excluded)."""
    series = load_required(store, req.refs, req.timeframe)
    bench = series.get(req.benchmark) if req.benchmark is not None else None
    universe = {ref: s for ref, s in series.items() if ref != req.benchmark}
    rows = factor_study(
        universe,
        benchmark=bench,
        horizon_days=req.horizon_days,
        step_days=req.step_days,
        start=req.start,
    )
    return rows, len(universe)


def format_factors(rows: Sequence[FactorIC], n_instruments: int, horizon_days: int) -> str:
    note = (
        "Too few instruments for a meaningful cross-section (fewer than 10): read as anecdote."
        if n_instruments < 10  # noqa: PLR2004
        else "Mean IC above ~0.03 with a t-stat above 2 is a usable signal."
    )
    return (
        f"# Factor study: {n_instruments} instruments, {horizon_days}-day forward returns\n\n"
        f"{format_factor_study(rows)}\n\n{note}\n"
    )


STRATEGY_RETURNS_KEY = "strategy_returns"  # snapshot the goal wizard resamples (spec 011 D3)
_DAYS_PER_YEAR = 365.25


def strategy_returns_payload(
    strategy_id: str, risk_level: str | None, curve: Sequence[EquityPoint]
) -> dict[str, Any]:
    """Out-of-sample period returns of a walk-forward run, for the feasibility Monte Carlo.

    Floats on purpose (statistics, ADR 0002). ``periods_per_year`` comes from the data, so mixed
    calendars (stocks ~252, crypto ~365 bars a year) annualise correctly.

    Raises:
        ValueError: with fewer than two equity points or no time between them.
    """
    years = (curve[-1].ts - curve[0].ts).total_seconds() / 86_400 / _DAYS_PER_YEAR if curve else 0
    if len(curve) < 2 or years <= 0:  # noqa: PLR2004
        raise ValueError("out-of-sample curve too short")
    equity = [float(p.equity) for p in curve]
    returns = [b / a - 1 for a, b in pairwise(equity)]
    return {
        "strategy": strategy_id,
        "risk_level": risk_level,
        "start": curve[0].ts.isoformat(),
        "end": curve[-1].ts.isoformat(),
        "periods_per_year": round(len(returns) / years),
        "returns": returns,
    }


WALKFORWARD_PREFIX = "walkforward:"  # one snapshot per strategy, the latest run (spec 012 D3)


def finite(v: float | int) -> float | int | None:
    """``None`` for inf/NaN: JSON has no Infinity and Postgres JSONB refuses it."""
    return v if isinstance(v, int) or math.isfinite(v) else None


def _metrics(m: Metrics) -> dict[str, float | int | None]:
    return {k: finite(v) for k, v in m.as_dict().items()}


def walkforward_payload(
    res: WalkForwardResult, risk_level: str | None, sizing: str
) -> dict[str, Any]:
    """Everything the backtest viewer and the health bands need from one walk-forward run.

    Extends :func:`strategy_returns_payload` (same ``returns`` and calendar) with the stitched
    out-of-sample equity curve (Decimal money), metrics, folds and parameter stability.

    Raises:
        ValueError: when the out-of-sample curve is too short (see ``strategy_returns_payload``).
    """
    curve = res.oos.equity_curve
    return {
        **strategy_returns_payload(res.strategy_id, risk_level, curve),
        "sizing": sizing,
        "objective": res.objective,
        "in_sample_score": finite(res.in_sample_score),
        "out_of_sample_score": finite(res.out_of_sample_score),
        "equity": [{"ts": p.ts.isoformat(), "equity": p.equity} for p in curve],
        "metrics": _metrics(res.metrics),
        "folds": [
            {
                "index": f.index,
                "train_start": f.train_start.isoformat(),
                "train_end": f.train_end.isoformat(),
                "test_start": f.test_start.isoformat(),
                "test_end": f.test_end.isoformat(),
                "params": dict(f.params),
                "train_score": finite(f.train_score),
                "test": _metrics(f.test),
            }
            for f in res.folds
        ],
        "param_stability": {
            name: [{"value": v, "count": n} for v, n in sorted(counts.items())]
            for name, counts in res.param_counts().items()
        },
    }
