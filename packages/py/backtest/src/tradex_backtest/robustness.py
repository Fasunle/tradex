"""Parameter robustness (spec 005): is the best setting a plateau or a lucky spike?

A heatmap averages the objective over two parameters (all other parameters and, for
walk-forward input, all folds averaged). A good strategy shows a broad region of similar values;
an overfit one shows a single bright cell surrounded by poor ones.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from tradex_backtest.sweep import SweepRow


@dataclass(frozen=True, slots=True)
class Heatmap:
    metric: str
    x_name: str
    y_name: str
    x_values: tuple[Any, ...]
    y_values: tuple[Any, ...]
    cells: tuple[tuple[float, ...], ...]  # cells[y][x]; NaN = no data

    def _finite(self) -> list[float]:
        return [v for row in self.cells for v in row if math.isfinite(v)]

    @property
    def best(self) -> tuple[int, int] | None:
        """(y, x) index of the best cell."""
        best: tuple[int, int] | None = None
        for y, row in enumerate(self.cells):
            for x, v in enumerate(row):
                if math.isfinite(v) and (best is None or v > self.cells[best[0]][best[1]]):
                    best = (y, x)
        return best

    @property
    def share_positive(self) -> float:
        values = self._finite()
        return sum(1 for v in values if v > 0) / len(values) if values else 0.0

    @property
    def neighbour_ratio(self) -> float:
        """Mean of the best cell's 4 neighbours / best value. ~1 = plateau, << 1 = spike.

        NaN when there is no positive best cell or it has no neighbours.
        """
        b = self.best
        if b is None or self.cells[b[0]][b[1]] <= 0:
            return math.nan
        y, x = b
        around = [
            self.cells[j][i]
            for j, i in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1))
            if 0 <= j < len(self.cells) and 0 <= i < len(self.cells[0])
        ]
        finite = [v for v in around if math.isfinite(v)]
        if not finite:
            return math.nan
        return (sum(finite) / len(finite)) / self.cells[y][x]


def heatmap(rows: Iterable[SweepRow], x: str, y: str, metric: str = "sharpe") -> Heatmap:
    """Average ``metric`` per (x, y) over every row (other params, folds). Non-finite values
    (e.g. an infinite profit factor) are ignored."""
    sums: dict[tuple[Any, Any], list[float]] = {}
    xs: list[Any] = []
    ys: list[Any] = []
    for r in rows:
        if x not in r.params or y not in r.params:
            raise ValueError(f"rows lack parameters {x!r} and {y!r}")
        xv, yv = r.params[x], r.params[y]
        if xv not in xs:
            xs.append(xv)
        if yv not in ys:
            ys.append(yv)
        value = float(getattr(r.metrics, metric))
        bucket = sums.setdefault((xv, yv), [])
        if math.isfinite(value):
            bucket.append(value)
    xs.sort()
    ys.sort()
    cells = tuple(tuple(_avg(sums.get((xv, yv), [])) for xv in xs) for yv in ys)
    return Heatmap(metric, x, y, tuple(xs), tuple(ys), cells)


def _avg(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else math.nan


def format_heatmap(h: Heatmap, digits: int = 2) -> str:
    """Markdown table; the best cell is bold."""
    best = h.best
    head = f"| {h.y_name} \\ {h.x_name} | " + " | ".join(str(v) for v in h.x_values) + " |"
    sep = "|---" * (len(h.x_values) + 1) + "|"
    lines = [head, sep]
    for yi, (yv, row) in enumerate(zip(h.y_values, h.cells, strict=True)):
        cells = []
        for xi, v in enumerate(row):
            text = f"{v:.{digits}f}" if math.isfinite(v) else "n/a"
            cells.append(f"**{text}**" if best == (yi, xi) else text)
        lines.append(f"| {yv} | " + " | ".join(cells) + " |")
    ratio = h.neighbour_ratio
    lines.append("")
    lines.append(
        f"{h.metric}: positive in {h.share_positive:.0%} of cells; best cell's neighbours "
        + (f"average {ratio:.0%} of it" if math.isfinite(ratio) else "n/a")
        + " (plateau ≈ 100%, spike ≪ 100%)."
    )
    return "\n".join(lines)
