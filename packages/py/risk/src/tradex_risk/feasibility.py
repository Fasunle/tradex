"""Goal feasibility check (doc 04 §1): is your target realistic at your drawdown tolerance?

A bootstrap Monte Carlo resamples historical daily returns (from walk-forward backtests or live
results) into many possible futures and measures how often the target is reached and how deep
the drawdowns get. Statistics are floats (ADR 0002); the seed is fixed so the answer is
reproducible.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

DEFAULT_PATHS = 2_000
DEFAULT_SEED = 7
_MIN_HISTORY = 20
_MAX_TARGET = 10.0  # 1000%/yr: anything above is a typo
_MAX_HORIZON = 50


@dataclass(frozen=True, slots=True)
class Goal:
    target_annual_return: float  # 0.20 = 20%/yr
    horizon_years: float
    max_drawdown: float  # 0.15 = you can stomach a 15% fall from peak

    def __post_init__(self) -> None:
        if not -1 < self.target_annual_return < _MAX_TARGET:
            raise ValueError("target_annual_return must be within (-100%, 1000%)")
        if not 0 < self.horizon_years <= _MAX_HORIZON:
            raise ValueError("horizon_years must be within (0, 50]")
        if not 0 < self.max_drawdown < 1:
            raise ValueError("max_drawdown must be within (0, 1)")


@dataclass(frozen=True, slots=True)
class MonteCarloResult:
    paths: int
    probability_of_target: float
    median_annual_return: float
    median_max_drawdown: float
    p95_max_drawdown: float
    probability_drawdown_breach: float  # share of paths whose max drawdown exceeds your limit


@dataclass(frozen=True, slots=True)
class FeasibilityReport:
    goal: Goal
    result: MonteCarloResult
    realistic: bool
    suggestions: tuple[str, ...]

    def summary(self) -> str:
        r, g = self.result, self.goal
        head = (
            f"Target {g.target_annual_return:.0%}/yr with max drawdown {g.max_drawdown:.0%}: "
            f"estimated probability {r.probability_of_target:.0%}. Median outcome "
            f"{r.median_annual_return:.1%}/yr, median max drawdown {r.median_max_drawdown:.1%}, "
            f"95th percentile {r.p95_max_drawdown:.1%}."
        )
        return " ".join((head, *self.suggestions))


def _max_drawdowns(equity: np.ndarray) -> np.ndarray:
    peaks = np.maximum.accumulate(equity, axis=1)
    return np.asarray(np.max(1 - equity / peaks, axis=1))


def monte_carlo(
    daily_returns: Sequence[float],
    goal: Goal,
    *,
    periods_per_year: int = 252,
    paths: int = DEFAULT_PATHS,
    seed: int = DEFAULT_SEED,
) -> MonteCarloResult:
    """Bootstrap ``paths`` futures of ``horizon_years`` from ``daily_returns``.

    Raises:
        ValueError: with fewer than 20 returns, non-finite values, or bad parameters.
    """
    returns = np.asarray(daily_returns, dtype=float)
    if returns.size < _MIN_HISTORY:
        raise ValueError(f"need at least {_MIN_HISTORY} daily returns")
    if not np.all(np.isfinite(returns)) or np.any(returns <= -1):
        raise ValueError("returns must be finite and above -100%")
    if paths < 1 or periods_per_year < 1:
        raise ValueError("paths and periods_per_year must be >= 1")
    steps = max(1, round(goal.horizon_years * periods_per_year))
    rng = np.random.default_rng(seed)
    sample = rng.choice(returns, size=(paths, steps), replace=True)
    equity = np.cumprod(1 + sample, axis=1)
    start = np.ones((paths, 1))
    drawdowns = _max_drawdowns(np.hstack([start, equity]))
    annual = equity[:, -1] ** (1 / goal.horizon_years) - 1
    return MonteCarloResult(
        paths=paths,
        probability_of_target=float(np.mean(annual >= goal.target_annual_return)),
        median_annual_return=float(np.median(annual)),
        median_max_drawdown=float(np.median(drawdowns)),
        p95_max_drawdown=float(np.percentile(drawdowns, 95)),
        probability_drawdown_breach=float(np.mean(drawdowns > goal.max_drawdown)),
    )


def assess(
    daily_returns: Sequence[float],
    goal: Goal,
    *,
    periods_per_year: int = 252,
    paths: int = DEFAULT_PATHS,
    seed: int = DEFAULT_SEED,
    min_probability: float = 0.5,
) -> FeasibilityReport:
    """Run the Monte Carlo and turn it into a verdict with concrete options."""
    r = monte_carlo(daily_returns, goal, periods_per_year=periods_per_year, paths=paths, seed=seed)
    suggestions: list[str] = []
    target_ok = r.probability_of_target >= min_probability
    drawdown_ok = r.p95_max_drawdown <= goal.max_drawdown
    if not target_ok:
        suggestions.append(
            f"Lower the target to about {max(r.median_annual_return, 0.0):.0%}/yr "
            "(the median outcome), or extend the horizon."
        )
    if not drawdown_ok:
        suggestions.append(
            f"Drawdowns of {r.p95_max_drawdown:.0%} are plausible (95th percentile): accept a "
            "larger drawdown or choose a lower risk level."
        )
    return FeasibilityReport(goal, r, target_ok and drawdown_ok, tuple(suggestions))
