"""How good is a bot or a strategy for the risk it takes? (spec 017)

Pure functions. A score is 0 to 100 from four parts, linear between "nothing" and "full":

- profit for the risk taken: yearly Sharpe ratio, 0 to 2 (40 points);
- the largest fall from the peak: 15% to 0% (20);
- money won per 1 lost (profit factor): 1 to 2 (20);
- the chance that the average return is above zero, so not luck: 50% to 95% (20).

There is no score without enough days *and* closed trades. Statistics are floats (ADR 0002);
suggested funding is ``Decimal``, rounded down. Everything here is advice: nothing moves money.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal
from enum import StrEnum
from typing import Final

import numpy as np

from tradex_api.drift import Status, max_drawdown

MIN_DAYS: Final = 20  # for a score (as for health, spec 012)
MIN_TRADES: Final = 10
PROVEN_DAYS: Final = 28  # for more funds, or for closing a loser (doc 04 §5)
PROVEN_TRADES: Final = 30
GOOD_SCORE: Final = 70
FAIR_SCORE: Final = 40

FULL_SHARPE: Final = 2.0
WORST_DRAWDOWN: Final = 0.15  # the account's kill-switch level
FULL_PROFIT_FACTOR: Final = 2.0
FULL_CONFIDENCE: Final = 0.95

CENT: Final = Decimal("0.01")
_MIN_SD: Final = 1e-12  # below this, returns are constant up to rounding


@dataclass(frozen=True, slots=True)
class Record:
    """Results to judge: period returns (after fees) and closed trades."""

    returns: Sequence[float]
    periods_per_year: int
    trades: int
    profit_factor: float | None  # None without a losing trade

    @property
    def total_return(self) -> float:
        return float(np.prod(np.asarray(self.returns, dtype=float) + 1) - 1)

    @property
    def proven(self) -> bool:
        return len(self.returns) >= PROVEN_DAYS and self.trades >= PROVEN_TRADES


@dataclass(frozen=True, slots=True)
class Score:
    risk_return: float  # of 40
    drawdown: float  # of 20
    trade_quality: float  # of 20
    reliability: float  # of 20

    @property
    def total(self) -> int:
        return round(self.risk_return + self.drawdown + self.trade_quality + self.reliability)


def _points(value: float, nothing: float, full: float, points: int) -> float:
    return points * min(1.0, max(0.0, (value - nothing) / (full - nothing)))


def score(r: Record) -> Score | None:
    """The score, or None without enough days and closed trades."""
    n = len(r.returns)
    if n < MIN_DAYS or r.trades < MIN_TRADES:
        return None
    sd = float(np.std(r.returns, ddof=1))
    per_period = float(np.mean(r.returns)) / sd if sd > _MIN_SD else 0.0
    confidence = 0.5 * (1 + math.erf(per_period * math.sqrt(n) / math.sqrt(2)))
    pf = r.profit_factor
    if pf is None:  # nothing lost: full marks, unless the open positions say otherwise
        pf = FULL_PROFIT_FACTOR if r.total_return > 0 else 1.0
    return Score(
        risk_return=_points(per_period * math.sqrt(r.periods_per_year), 0, FULL_SHARPE, 40),
        drawdown=_points(max_drawdown(r.returns), WORST_DRAWDOWN, 0, 20),
        trade_quality=_points(pf, 1, FULL_PROFIT_FACTOR, 20),
        reliability=_points(confidence, 0.5, FULL_CONFIDENCE, 20),
    )


class Advice(StrEnum):
    RAISE = "raise"
    KEEP = "keep"
    REDUCE = "reduce"
    CLOSE = "close"
    TOO_EARLY = "too_early"


# Suggested funding as a multiple of today's; no entry means no change.
FUNDING_STEP: Final = {
    Advice.RAISE: Decimal("1.5"),
    Advice.REDUCE: Decimal("0.5"),
    Advice.CLOSE: Decimal(0),
}


@dataclass(frozen=True, slots=True)
class BotFacts:
    record: Record
    health: Status
    allocation: Decimal
    days_since_raise: int | None  # None if its funding was never raised


@dataclass(frozen=True, slots=True)
class BotAdvice:
    score: Score | None
    advice: Advice
    reason: str
    suggested_allocation: Decimal | None


def _missing(r: Record, days: int, trades: int) -> list[str]:
    """What the record still lacks, e.g. ``["3 more days", "1 more closed trade"]``."""
    lacks = ((days - len(r.returns), "day"), (trades - r.trades, "closed trade"))
    return [f"{n} more {what}{'' if n == 1 else 's'}" for n, what in lacks if n > 0]


def _missing_for_raise(f: BotFacts, s: Score) -> list[str]:
    out = _missing(f.record, PROVEN_DAYS, PROVEN_TRADES)
    if s.total < GOOD_SCORE:
        out.append(f"a score of {GOOD_SCORE}")
    if f.health is Status.YELLOW:
        out.append("results in line with its backtest (it is drifting)")
    if f.health is Status.UNKNOWN:
        out.append("a backtest to compare with (no walk-forward stored)")
    if f.days_since_raise is not None and f.days_since_raise < PROVEN_DAYS:
        out.append(
            f"{PROVEN_DAYS} days on its current funds (raised {f.days_since_raise} days ago)"
        )
    if f.allocation <= 0:
        out.append("some funding (it has no funds)")
    return out


def _profitable(f: BotFacts, s: Score, result: str) -> tuple[Advice, str]:
    """More funds, or what is missing for them."""
    if s.total < FAIR_SCORE:
        return (
            Advice.REDUCE,
            f"{result}, but its score of {s.total} says the risk is too high for that.",
        )
    missing = _missing_for_raise(f, s)
    if missing:
        return Advice.KEEP, f"{result}. For more funds: {'; '.join(missing)}."
    return Advice.RAISE, f"{result}, in line with its backtest."


def _decide(f: BotFacts, s: Score | None) -> tuple[Advice, str]:
    """The first matching rule wins (the table in spec 017)."""
    total = f.record.total_return
    result = f"{total:+.1%} over {len(f.record.returns)} days and {f.record.trades} closed trades"
    if f.health is Status.RED:
        if total < 0:
            return Advice.CLOSE, f"{result}, and far worse than its backtest."
        return Advice.REDUCE, f"{result}, but far outside what its backtest expects."
    if s is None:
        missing = " and ".join(_missing(f.record, MIN_DAYS, MIN_TRADES))
        return Advice.TOO_EARLY, f"Needs {missing} for a score."
    if total > 0:
        return _profitable(f, s, result)
    if total < 0 and f.record.proven:
        return Advice.CLOSE, f"Losing money: {result}."
    return Advice.REDUCE, f"Not making money: {result}."


def advise(f: BotFacts) -> BotAdvice:
    """What to do with a bot's funds, why, and the funding that would mean."""
    s = score(f.record)
    advice, reason = _decide(f, s)
    step = FUNDING_STEP.get(advice)
    amount = None if step is None else (f.allocation * step).quantize(CENT, rounding=ROUND_DOWN)
    return BotAdvice(s, advice, reason, amount)


class Rating(StrEnum):
    GOOD = "good"
    FAIR = "fair"
    POOR = "poor"
    UNRATED = "unrated"


@dataclass(frozen=True, slots=True)
class StrategyRating:
    rating: Rating
    score: int | None  # the lower of the two
    backtest: Score | None
    live: Score | None


def rate_strategy(backtest: Record | None, live: Record | None) -> StrategyRating:
    """Rate a strategy by the lower of its backtest and live scores."""
    b, x = (score(r) if r is not None else None for r in (backtest, live))
    known = [s.total for s in (b, x) if s is not None]
    if not known:
        return StrategyRating(Rating.UNRATED, None, None, None)
    lowest = min(known)
    if lowest >= GOOD_SCORE:
        rating = Rating.GOOD
    else:
        rating = Rating.FAIR if lowest >= FAIR_SCORE else Rating.POOR
    return StrategyRating(rating, lowest, b, x)


__all__ = [
    "Advice",
    "BotAdvice",
    "BotFacts",
    "Rating",
    "Record",
    "Score",
    "StrategyRating",
    "advise",
    "rate_strategy",
    "score",
]
