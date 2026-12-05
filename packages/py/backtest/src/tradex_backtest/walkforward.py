"""Walk-forward validation (spec 005): tune on the past, judge on the unseen next window.

    |---- train 1 ----|-- test 1 --|
                |---- train 2 ----|-- test 2 --|
                            |---- train 3 ----|-- test 3 --|

Each fold backtests every grid combination on its train window, picks the best by the objective
and runs that combination on the following test window. The test windows are stitched into one
out-of-sample (OOS) account. Bars before a window are indicator warm-up only, so no fold ever
sees its test data while choosing parameters.
"""

from __future__ import annotations

import itertools
import math
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from tradex_backtest.metrics import Metrics, compute_metrics
from tradex_backtest.simulator import BacktestConfig, BacktestResult, EquityPoint, Simulator
from tradex_backtest.sizing import Sizer
from tradex_backtest.sweep import SweepRow
from tradex_core.market import InstrumentRef
from tradex_quant.series import PriceSeries
from tradex_quant.strategy import Strategy

Params = dict[str, Any]


@dataclass(frozen=True, slots=True)
class WalkForwardConfig:
    train_days: int = 730
    test_days: int = 182
    objective: str = "sharpe"  # any Metrics field; higher is better
    min_trades: int = 0  # train rows with fewer trades can't be chosen

    def __post_init__(self) -> None:
        if self.train_days < 1 or self.test_days < 1:
            raise ValueError("train_days and test_days must be >= 1")
        if self.objective not in Metrics.__dataclass_fields__:
            raise ValueError(f"unknown objective {self.objective!r}")
        if self.min_trades < 0:
            raise ValueError("min_trades must be >= 0")


@dataclass(frozen=True, slots=True)
class Fold:
    index: int
    train_start: datetime
    train_end: datetime
    test_start: datetime
    test_end: datetime
    params: Params
    train_score: float
    train_rows: tuple[SweepRow, ...]
    test: Metrics


@dataclass(frozen=True, slots=True)
class WalkForwardResult:
    strategy_id: str
    folds: tuple[Fold, ...]
    oos: BacktestResult
    metrics: Metrics
    objective: str

    @property
    def in_sample_score(self) -> float:
        """Mean train objective of the chosen parameters."""
        return _mean([f.train_score for f in self.folds])

    @property
    def out_of_sample_score(self) -> float:
        """Mean test objective of the same parameters: the gap to in-sample is the overfit."""
        return _mean([_score(f.test, self.objective) for f in self.folds])

    def param_counts(self) -> dict[str, Counter[Any]]:
        """How often each value of each parameter was chosen across folds."""
        out: dict[str, Counter[Any]] = {}
        for f in self.folds:
            for k, v in f.params.items():
                out.setdefault(k, Counter())[v] += 1
        return out


def _mean(values: Sequence[float]) -> float:
    finite = [v for v in values if math.isfinite(v)]
    return sum(finite) / len(finite) if finite else math.nan


def _score(m: Metrics, objective: str) -> float:
    value = float(getattr(m, objective))
    return value if math.isfinite(value) else -math.inf


def grid_combinations(grid: Mapping[str, Sequence[Any]]) -> list[Params]:
    keys = list(grid)
    return [dict(zip(keys, combo, strict=True)) for combo in itertools.product(*grid.values())]


def fold_windows(
    first: datetime, last: datetime, cfg: WalkForwardConfig
) -> list[tuple[datetime, datetime, datetime, datetime]]:
    """(train_start, train_end, test_start, test_end) per fold; the last test may be shorter."""
    train, test = timedelta(days=cfg.train_days), timedelta(days=cfg.test_days)
    windows = []
    start = first
    while start + train < last:
        test_start = start + train
        windows.append((start, test_start, test_start, min(test_start + test, last)))
        start += test
    return windows


def _first_decision(series: Mapping[InstrumentRef, PriceSeries]) -> datetime:
    return min(s.available_at(0) for s in series.values() if len(s))


def _last_known(series: Mapping[InstrumentRef, PriceSeries]) -> datetime:
    return max(s.available_at(len(s) - 1) for s in series.values() if len(s))


def walk_forward(
    factory: Callable[..., Strategy],
    grid: Mapping[str, Sequence[Any]],
    series: Mapping[InstrumentRef, PriceSeries],
    config: BacktestConfig,
    *,
    wf: WalkForwardConfig,
    sizer_factory: Callable[[], Sizer],
    first: datetime | None = None,
) -> WalkForwardResult:
    """Run the walk-forward. ``first`` is the first train decision (default ``config.start`` or
    the first bar); earlier bars serve as warm-up.

    Raises:
        ValueError: if the grid is empty or the history is too short for one fold.
    """
    combos = grid_combinations(grid)
    if not combos or not series:
        raise ValueError("need a non-empty grid and price series")
    begin = first or config.start or _first_decision(series)
    windows = fold_windows(begin, _last_known(series), wf)
    if not windows:
        raise ValueError(
            f"history too short: need more than {wf.train_days} days after {begin.date()}"
        )

    def run(params: Params, start: datetime, end: datetime) -> BacktestResult:
        cfg = replace(config, start=start, end=end)
        return Simulator(factory(**params), series, cfg, sizer_factory()).run()

    folds: list[Fold] = []
    results: list[BacktestResult] = []
    for i, (tr_start, tr_end, te_start, te_end) in enumerate(windows):
        rows = tuple(SweepRow(p, compute_metrics(run(p, tr_start, tr_end))) for p in combos)
        best = _choose(rows, wf)
        test_result = run(best.params, te_start, te_end)
        results.append(test_result)
        folds.append(
            Fold(
                i + 1,
                tr_start,
                tr_end,
                te_start,
                te_end,
                best.params,
                _score(best.metrics, wf.objective),
                rows,
                compute_metrics(test_result),
            )
        )
    oos = stitch(results)
    return WalkForwardResult(oos.strategy_id, tuple(folds), oos, compute_metrics(oos), wf.objective)


def _choose(rows: Sequence[SweepRow], wf: WalkForwardConfig) -> SweepRow:
    """Best eligible row; ties keep grid order. Falls back to all rows if none is eligible."""
    eligible = [r for r in rows if r.metrics.trades >= wf.min_trades] or list(rows)
    return max(eligible, key=lambda r: _score(r.metrics, wf.objective))


def stitch(results: Sequence[BacktestResult]) -> BacktestResult:
    """Chain fold results into one account: each fold starts at the previous fold's final
    equity. Amounts are scaled by the same factor; trades are kept as recorded per fold."""
    if not results:
        raise ValueError("nothing to stitch")
    initial = results[0].initial_cash
    scale = Decimal(1)
    curve: list[EquityPoint] = []
    costs = notional = Decimal(0)
    for r in results:
        curve.extend(
            EquityPoint(p.ts, p.equity * scale, p.invested * scale) for p in r.equity_curve
        )
        costs += r.costs_paid * scale
        notional += r.traded_notional * scale
        if r.equity_curve:
            scale *= r.equity_curve[-1].equity / r.initial_cash
    return BacktestResult(
        results[0].strategy_id,
        curve,
        [t for r in results for t in r.trades],
        initial,
        costs,
        notional,
        max(r.periods_per_year for r in results),
        sorted({a for r in results for a in r.assumptions}),
    )
