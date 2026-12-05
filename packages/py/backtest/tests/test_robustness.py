import math

import pytest

from tradex_backtest.metrics import Metrics
from tradex_backtest.robustness import Heatmap, format_heatmap, heatmap
from tradex_backtest.sweep import SweepRow


def m(sharpe: float) -> Metrics:
    return Metrics(0, 0, 0, sharpe, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)


def rows(table: dict[tuple[int, int], list[float]]) -> list[SweepRow]:
    return [
        SweepRow({"a": a, "b": b, "c": i}, m(v))
        for (a, b), values in table.items()
        for i, v in enumerate(values)
    ]


def test_heatmap_averages_other_params_and_sorts_axes() -> None:
    h = heatmap(
        rows({(2, 1): [1.0, 3.0], (1, 1): [0.5], (1, 2): [-1.0], (2, 2): [math.inf]}), "a", "b"
    )
    assert h.x_values == (1, 2)
    assert h.y_values == (1, 2)
    assert h.cells[0] == (0.5, 2.0)
    assert h.cells[1][0] == -1.0
    assert math.isnan(h.cells[1][1])  # only an infinite value: ignored
    assert h.best == (0, 1)
    assert h.share_positive == pytest.approx(2 / 3)


def test_plateau_vs_spike() -> None:
    plateau = Heatmap("sharpe", "a", "b", (1, 2, 3), (1,), ((0.9, 1.0, 0.95),))
    assert plateau.neighbour_ratio == pytest.approx(0.925)
    spike = Heatmap("sharpe", "a", "b", (1, 2, 3), (1,), ((0.0, 1.0, 0.1),))
    assert spike.neighbour_ratio == pytest.approx(0.05)


def test_neighbour_ratio_edge_cases() -> None:
    assert math.isnan(Heatmap("s", "a", "b", (1,), (1,), ((1.0,),)).neighbour_ratio)
    assert math.isnan(Heatmap("s", "a", "b", (1, 2), (1,), ((-1.0, -2.0),)).neighbour_ratio)
    assert math.isnan(Heatmap("s", "a", "b", (1, 2), (1,), ((1.0, math.nan),)).neighbour_ratio)
    empty = Heatmap("s", "a", "b", (), (), ())
    assert empty.best is None
    assert empty.share_positive == 0.0


def test_missing_parameter() -> None:
    with pytest.raises(ValueError, match="lack"):
        heatmap([SweepRow({"a": 1}, m(1))], "a", "b")


def test_format_marks_the_best_cell() -> None:
    text = format_heatmap(
        heatmap(rows({(1, 1): [0.5], (2, 1): [1.5], (1, 2): [math.inf]}), "a", "b")
    )
    assert "| b \\ a | 1 | 2 |" in text
    assert "**1.50**" in text
    assert "n/a" in text
    assert "positive in 100% of cells" in text
    single = format_heatmap(Heatmap("sharpe", "a", "b", (1,), (1,), ((1.0,),)))
    assert "neighbours n/a" in single
