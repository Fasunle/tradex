import math

import pytest

from tradex_core.market import AssetClass
from tradex_quant.analysis import (
    COMPOSITE,
    FactorIC,
    _summary,
    factor_study,
    format_factor_study,
    spearman,
)
from tradex_quant.testing import DAY, T0, close_series


def test_spearman() -> None:
    assert spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    assert spearman([1, 1, 2, 3], [1, 2, 3, 4]) == pytest.approx(0.9486833)
    assert math.isnan(spearman([1, 2], [1, 2]))
    assert math.isnan(spearman([1, 1, 1], [1, 2, 3]))
    with pytest.raises(ValueError, match="length"):
        spearman([1, 2, 3], [1, 2])


def drifting(n: int = 6, bars: int = 420) -> dict[str, object]:
    """Steady exponential trends: momentum ranks equal forward-return ranks."""
    return {
        f"C{i}": close_series([100 * (1 + 0.0005 * (i + 1)) ** t for t in range(bars)], f"C{i}/USD")
        for i in range(n)
    }


def test_momentum_predicts_steady_trends() -> None:
    rows = {r.factor: r for r in factor_study(drifting(), horizon_days=21, step_days=21)}  # type: ignore[arg-type]
    mom = rows["momentum"]
    assert mom.periods > 3
    assert mom.mean_ic == pytest.approx(1.0)
    assert mom.hit_rate == 1.0
    assert mom.spread > 0
    assert len(mom.quantile_returns) == 5
    assert COMPOSITE in rows


def test_benchmark_start_and_short_cross_sections() -> None:
    series = drifting(n=2)
    bench = close_series([100.0] * 420, "BENCH", AssetClass.EQUITY)
    rows = factor_study(series, benchmark=bench, start=T0 + 300 * DAY)  # type: ignore[arg-type]
    assert all(r.periods == 0 for r in rows)  # 2 names: never a cross-section
    assert all(math.isnan(r.mean_ic) for r in rows)


def test_validation_and_empty_input() -> None:
    with pytest.raises(ValueError, match="horizon"):
        factor_study({}, horizon_days=0)
    with pytest.raises(ValueError, match="horizon"):
        factor_study({}, n_quantiles=1)
    assert factor_study({}) == []


def test_summary_single_period_and_constant_ic() -> None:
    one = _summary("x", [0.5], [[0.01, 0.02]])
    assert (one.periods, one.mean_ic) == (1, 0.5)
    assert one.spread == pytest.approx(0.01)
    assert math.isnan(one.t_stat)
    flat = _summary("x", [0.2, 0.2], [[0.0, 0.0, 0.0]])
    assert math.isnan(flat.t_stat)  # zero spread of IC


def test_format_sorts_by_ic_and_shows_gaps() -> None:
    rows = [
        FactorIC("weak", 10, 0.01, 0.1, 0.3, 0.5, 0.0, (0.0, 0.0)),
        FactorIC("none", 0, math.nan, math.nan, math.nan, math.nan, math.nan, ()),
        FactorIC("strong", 10, 0.08, 0.1, 2.5, 0.7, 0.03, (0.0, 0.03)),
    ]
    text = format_factor_study(rows)
    lines = text.splitlines()
    assert lines[2].startswith("| strong")
    assert lines[-1].startswith("| none")
    assert "n/a" in lines[-1]


def test_late_listings_join_the_cross_section_when_they_have_data() -> None:
    series = drifting(n=4)
    late = close_series([100 * 1.001**t for t in range(120)], "LATE/USD")
    shifted = {**series, "LATE": late.head(len(late))}
    # LATE's bars start at T0 as well but end early: no forward return after its last bar
    rows = {r.factor: r for r in factor_study(shifted, horizon_days=21, step_days=21)}  # type: ignore[arg-type]
    assert rows["momentum"].periods > 0
