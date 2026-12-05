"""Parameter grid sweep: run a backtest per parameter combination and collect metrics."""

from __future__ import annotations

import itertools
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from tradex_backtest.metrics import Metrics, compute_metrics
from tradex_backtest.simulator import BacktestResult
from tradex_quant.strategy import Strategy


@dataclass(frozen=True, slots=True)
class SweepRow:
    params: dict[str, Any]
    metrics: Metrics


def sweep(
    factory: Callable[..., Strategy],
    grid: Mapping[str, Sequence[Any]],
    run: Callable[[Strategy], BacktestResult],
) -> list[SweepRow]:
    """Every combination of ``grid`` values, in grid order. Pick parameters out of sample only
    (walk-forward, Day 5): the best in-sample row is usually overfit."""
    keys = list(grid)
    rows = []
    for combo in itertools.product(*(grid[k] for k in keys)):
        params = dict(zip(keys, combo, strict=True))
        rows.append(SweepRow(params, compute_metrics(run(factory(**params)))))
    return rows
