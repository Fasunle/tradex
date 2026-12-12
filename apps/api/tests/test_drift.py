"""Health bands (spec 012 D2): live n-day return vs the backtest's resampled n-day returns."""

import math

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tradex_api.drift import MIN_DAYS, SIGMA, Backtest, Status, bands, judge, max_drawdown

# A backtest that earns about 0.1% a day with 1% noise, on a crypto (365-day) calendar.
BACKTEST = Backtest(
    [float(x) for x in np.random.default_rng(1).normal(0.001, 0.01, 500)], periods_per_year=365
)


def test_bands_are_ordered_and_reproducible() -> None:
    b = bands(BACKTEST, days=30)
    assert b.p2_5 <= b.p10 <= b.p50
    assert b.std > 0
    assert 0 < b.p95_max_drawdown < 1
    assert bands(BACKTEST, days=30) == b  # fixed seed


def test_the_horizon_follows_the_backtest_calendar() -> None:
    """252 bars a year: 365 calendar days are 252 bars, so the spread is like 252 daily draws."""
    stocks = Backtest(BACKTEST.returns, periods_per_year=252)
    assert bands(stocks, days=365).std < bands(BACKTEST, days=365).std


def test_max_drawdown() -> None:
    assert max_drawdown([]) == 0
    assert max_drawdown([0.1, 0.1]) == 0
    assert max_drawdown([0.1, -0.5, 0.2]) == pytest.approx(0.5)
    assert max_drawdown([-0.1, -0.1]) == pytest.approx(0.19)


def test_not_enough_days_is_unknown() -> None:
    verdict = judge([0.001] * (MIN_DAYS - 1), BACKTEST, "trend")
    assert verdict.status is Status.UNKNOWN
    assert verdict.reason == "needs 20 days of a running bot (19 so far)"
    assert verdict.action == "Wait for more data."
    assert verdict.live_return is not None  # the numbers are still shown
    assert verdict.bands is None


@pytest.mark.parametrize("backtest", [None, Backtest([0.01] * 5, 365)])
def test_no_usable_backtest_is_unknown(backtest: Backtest | None) -> None:
    verdict = judge([0.001] * 30, backtest, "trend")
    assert verdict.status is Status.UNKNOWN
    assert verdict.reason == "no walk-forward results for trend"
    assert verdict.action == "Run `pnpm walkforward --strategy trend`."


def test_in_line_with_the_backtest_is_green() -> None:
    verdict = judge([0.001] * 30, BACKTEST, "trend")
    assert verdict.status is Status.GREEN
    assert verdict.action == "Keep running."
    assert verdict.reason.startswith("in line with the backtest: +3.0% over 30 days")
    assert verdict.z is not None
    assert abs(verdict.z) < 1


def test_a_little_below_the_10th_percentile_is_yellow() -> None:
    b = bands(BACKTEST, days=30)
    target = b.p10 - (b.p10 - b.p2_5) / 5  # just under p10: a smooth path, little drawdown
    daily = (1 + target) ** (1 / 30) - 1
    verdict = judge([daily] * 30, BACKTEST, "trend")
    assert verdict.status is Status.YELLOW
    assert verdict.action == "Watch it: review its recent trades."
    assert "below the backtest's 10th percentile" in verdict.reason
    assert SIGMA in verdict.reason


def test_far_below_is_red() -> None:
    verdict = judge([-0.01] * 30, BACKTEST, "trend")
    assert verdict.status is Status.RED
    assert verdict.action == "Consider pausing."
    assert "below the backtest's 2.5th percentile" in verdict.reason


def test_a_deep_drawdown_is_red_even_with_a_good_return() -> None:
    crash_and_recover = [0.02] * 14 + [-0.3] + [0.05] * 15
    verdict = judge(crash_and_recover, BACKTEST, "trend")
    assert verdict.live_return is not None
    assert verdict.bands is not None
    assert verdict.live_return >= verdict.bands.p10
    assert verdict.status is Status.RED
    assert "drawdown" in verdict.reason


def test_a_flat_backtest_has_no_z_score() -> None:
    flat = Backtest([0.0] * 50, 365)
    verdict = judge([0.0] * 25, flat, "flat")
    assert verdict.status is Status.GREEN
    assert verdict.z is None
    assert SIGMA not in verdict.reason


def test_bad_backtest_returns_are_refused() -> None:
    with pytest.raises(ValueError, match="finite"):
        bands(Backtest([math.nan] * 30, 365), days=30)
    with pytest.raises(ValueError, match="periods_per_year"):
        bands(Backtest([0.0] * 30, 0), days=30)


@settings(max_examples=25, deadline=None)
@given(st.integers(min_value=0, max_value=10_000), st.integers(min_value=20, max_value=120))
def test_bands_stay_ordered(seed: int, days: int) -> None:
    rng = np.random.default_rng(seed)
    bt = Backtest([float(x) for x in rng.normal(0.0, 0.02, 60)], periods_per_year=365)
    b = bands(bt, days=days)
    assert b.p2_5 <= b.p10 <= b.p50
    assert 0 <= b.p95_max_drawdown < 1


def test_a_bot_that_behaves_like_its_backtest_is_mostly_green() -> None:
    """Live series drawn from the backtest's own returns: 🔴 should be rare, 🟢 the norm."""
    rng = np.random.default_rng(99)
    statuses = [
        judge([float(x) for x in rng.choice(BACKTEST.returns, 40)], BACKTEST, "trend").status
        for _ in range(200)
    ]
    assert statuses.count(Status.GREEN) / len(statuses) >= 0.75
    assert statuses.count(Status.RED) / len(statuses) <= 0.12
