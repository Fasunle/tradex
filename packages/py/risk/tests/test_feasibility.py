import numpy as np
import pytest

from tradex_risk.feasibility import Goal, assess, monte_carlo

RNG = np.random.default_rng(42)
STEADY = list(RNG.normal(0.0006, 0.004, 500))  # ~16%/yr, low volatility
WILD = list(RNG.normal(0.0002, 0.03, 500))  # little drift, very volatile


@pytest.mark.parametrize(
    "kwargs",
    [
        {"target_annual_return": -1.0},
        {"target_annual_return": 10.0},
        {"horizon_years": 0},
        {"horizon_years": 51},
        {"max_drawdown": 0},
        {"max_drawdown": 1},
    ],
)
def test_goal_validation(kwargs: dict[str, float]) -> None:
    base = {"target_annual_return": 0.1, "horizon_years": 3, "max_drawdown": 0.15}
    with pytest.raises(ValueError, match=r"\w"):
        Goal(**{**base, **kwargs})


def test_monte_carlo_is_reproducible_with_a_fixed_seed() -> None:
    goal = Goal(0.10, 3, 0.15)
    a = monte_carlo(STEADY, goal, paths=500)
    b = monte_carlo(STEADY, goal, paths=500)
    assert a == b
    assert a.paths == 500
    assert monte_carlo(STEADY, goal, paths=500, seed=1) != a


def test_realistic_goal() -> None:
    report = assess(STEADY, Goal(0.08, 3, 0.20), paths=500)
    assert report.realistic
    assert report.suggestions == ()
    assert report.result.probability_of_target > 0.5
    assert 0 <= report.result.median_max_drawdown <= report.result.p95_max_drawdown
    assert "estimated probability" in report.summary()


def test_unrealistic_goal_gets_concrete_options() -> None:
    report = assess(WILD, Goal(0.50, 2, 0.10), paths=500)
    assert not report.realistic
    assert report.result.probability_of_target < 0.5
    assert report.result.probability_drawdown_breach > 0.5
    text = " ".join(report.suggestions)
    assert "Lower the target" in text
    assert "accept a larger drawdown" in text
    assert report.summary().startswith("Target 50%/yr with max drawdown 10%")


def test_drawdown_only_problem() -> None:
    report = assess(WILD, Goal(-0.5, 1, 0.05), paths=300)
    assert not report.realistic
    assert len(report.suggestions) == 1
    assert "drawdown" in report.suggestions[0]


@pytest.mark.parametrize(
    ("returns", "kwargs"),
    [
        ([0.01] * 5, {}),
        ([float("nan")] * 30, {}),
        ([-1.0] * 30, {}),
        ([0.001] * 30, {"paths": 0}),
        ([0.001] * 30, {"periods_per_year": 0}),
    ],
)
def test_bad_inputs(returns: list[float], kwargs: dict[str, int]) -> None:
    with pytest.raises(ValueError, match=r"\w"):
        monte_carlo(returns, Goal(0.1, 1, 0.2), **kwargs)
