"""Is a bot behaving like its backtest? (spec 012 D2)

The bot's live cumulative return over its last *n* days is compared with the distribution of
*n*-day returns bootstrapped from its strategy's walk-forward out-of-sample returns:

- ⚪ ``unknown``: fewer than 20 days of marks, or no usable walk-forward results;
- 🟢 ``green``: at or above the 10th percentile;
- 🟡 ``yellow``: between the 2.5th and the 10th;
- 🔴 ``red``: below the 2.5th, **or** a live drawdown beyond the backtest's 95th-percentile
  max drawdown over the same horizon.

Statistics are floats (ADR 0002) and the seed is fixed, so the same data gives the same answer.
A status only *suggests* an action; nothing here pauses a bot.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

import numpy as np

MIN_DAYS = 20
MIN_BACKTEST = 20  # fewer out-of-sample returns can't describe a distribution
PATHS = 2_000
SEED = 12
SIGMA = chr(0x3C3)  # sigma, spelled so linters see no look-alike letter
_DAYS_PER_YEAR = 365.25


class Status(StrEnum):
    GREEN = "green"
    YELLOW = "yellow"
    RED = "red"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class Backtest:
    """A strategy's walk-forward out-of-sample period returns and their calendar."""

    returns: Sequence[float]
    periods_per_year: int


@dataclass(frozen=True, slots=True)
class Bands:
    p2_5: float
    p10: float
    p50: float
    mean: float
    std: float
    p95_max_drawdown: float


@dataclass(frozen=True, slots=True)
class Verdict:
    status: Status
    action: str
    reason: str
    days: int
    live_return: float | None
    live_drawdown: float | None
    z: float | None
    bands: Bands | None


def _drawdowns(returns: np.ndarray) -> np.ndarray:
    """Max drawdown of each row's compounded path, starting from 1 (0.25 = 25%)."""
    start = np.ones((returns.shape[0], 1))
    equity = np.cumprod(np.hstack([start, returns + 1]), axis=1)
    return np.asarray(np.max(1 - equity / np.maximum.accumulate(equity, axis=1), axis=1))


def max_drawdown(returns: Sequence[float]) -> float:
    """The deepest fall from a peak of the compounded path (0.25 = 25%), from a start of 1."""
    return float(_drawdowns(np.asarray([returns], dtype=float).reshape(1, -1))[0])


def bands(backtest: Backtest, days: int, *, paths: int = PATHS, seed: int = SEED) -> Bands:
    """Percentiles of ``days``-day compounded returns resampled from the backtest.

    ``days`` are calendar days, converted to bars with the backtest's own calendar (~252 bars a
    year for stocks, ~365 for daily crypto), so mixed markets compare like with like.

    Raises:
        ValueError: on non-finite returns, returns at or below -100%, or a bad calendar.
    """
    returns = np.asarray(backtest.returns, dtype=float)
    if not np.all(np.isfinite(returns)) or np.any(returns <= -1):
        raise ValueError("backtest returns must be finite and above -100%")
    if backtest.periods_per_year < 1:
        raise ValueError("periods_per_year must be >= 1")
    steps = max(1, round(days * backtest.periods_per_year / _DAYS_PER_YEAR))
    sample = np.random.default_rng(seed).choice(returns, size=(paths, steps), replace=True)
    total = np.prod(1 + sample, axis=1) - 1
    p2_5, p10, p50 = np.percentile(total, [2.5, 10, 50])
    return Bands(
        p2_5=float(p2_5),
        p10=float(p10),
        p50=float(p50),
        mean=float(np.mean(total)),
        std=float(np.std(total)),
        p95_max_drawdown=float(np.percentile(_drawdowns(sample), 95)),
    )


def judge(daily: Sequence[float], backtest: Backtest | None, strategy: str) -> Verdict:
    """The health of a bot from its live daily returns (one per calendar day)."""
    days = len(daily)
    live = float(np.prod(np.asarray(daily, dtype=float) + 1) - 1)
    drawdown = max_drawdown(daily)

    def verdict(status: Status, action: str, reason: str, b: Bands | None = None) -> Verdict:
        z = (live - b.mean) / b.std if b is not None and b.std > 0 else None
        return Verdict(status, action, reason, days, live, drawdown, z, b)

    if days < MIN_DAYS:
        return verdict(
            Status.UNKNOWN,
            "Wait for more data.",
            f"needs {MIN_DAYS} days of a running bot ({days} so far)",
        )
    if backtest is None or len(backtest.returns) < MIN_BACKTEST:
        return verdict(
            Status.UNKNOWN,
            f"Run `pnpm walkforward --strategy {strategy}`.",
            f"no walk-forward results for {strategy}",
        )
    b = bands(backtest, days)
    z = f"; {(live - b.mean) / b.std:+.1f}{SIGMA}" if b.std > 0 else ""
    over = f"{live:+.1%} over {days} days"
    if live < b.p2_5:
        return verdict(
            Status.RED,
            "Consider pausing.",
            f"broken: {over} is below the backtest's 2.5th percentile ({b.p2_5:+.1%}){z}",
            b,
        )
    if drawdown > b.p95_max_drawdown:
        return verdict(
            Status.RED,
            "Consider pausing.",
            f"broken: drawdown {drawdown:.1%} is beyond the backtest's 95th percentile "
            f"({b.p95_max_drawdown:.1%}) for {days} days",
            b,
        )
    if live < b.p10:
        return verdict(
            Status.YELLOW,
            "Watch it: review its recent trades.",
            f"drifting: {over} is below the backtest's 10th percentile ({b.p10:+.1%}){z}",
            b,
        )
    return verdict(
        Status.GREEN,
        "Keep running.",
        f"in line with the backtest: {over} (median {b.p50:+.1%}, 10th percentile {b.p10:+.1%}){z}",
        b,
    )
