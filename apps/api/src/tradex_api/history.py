"""Equity history for the overview chart (spec 011), in Decimal.

Returns are **time-weighted**: a deposit or withdrawal between two points is taken out of that
step's change, so money you add is never shown as a gain and money you take out is never shown
as a drawdown. ``growth`` is your first equity grown by that return (comparable with the
benchmark line); ``drawdown`` is the fall of that curve from its peak.
"""

from __future__ import annotations

import bisect
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Final

from tradex_db.equity_store import EquityPoint

ZERO: Final = Decimal(0)
ONE: Final = Decimal(1)
_SECONDS_PER_YEAR: Final = Decimal(86_400) * Decimal("365.25")
_MONTHS: Final = Decimal(12)

Flow = tuple[datetime, Decimal]  # (when, amount): + deposit, - withdrawal
Close = tuple[datetime, Decimal]  # benchmark daily close


@dataclass(frozen=True, slots=True)
class HistoryRow:
    at: datetime
    equity: Decimal
    growth: Decimal
    benchmark: Decimal | None
    drawdown: Decimal


@dataclass(frozen=True, slots=True)
class Summary:
    start_equity: Decimal | None
    end_equity: Decimal | None
    return_ex_deposits: Decimal
    max_drawdown: Decimal
    current_drawdown: Decimal


@dataclass(frozen=True, slots=True)
class Goal:
    starting_capital: Decimal
    target_annual_return: Decimal
    horizon_years: Decimal
    monthly_contribution: Decimal
    max_drawdown: Decimal


@dataclass(frozen=True, slots=True)
class Progress:
    elapsed_years: Decimal
    required_return_to_date: Decimal
    actual_return_to_date: Decimal
    on_track: bool
    target_value: Decimal
    equity: Decimal
    current_drawdown: Decimal
    max_drawdown: Decimal


def _flows_between(flows: Sequence[Flow], after: datetime, upto: datetime) -> Decimal:
    return sum((amount for at, amount in flows if after < at <= upto), ZERO)


def _close_at(closes: Sequence[Close], at: datetime) -> Decimal | None:
    i = bisect.bisect_right([c[0] for c in closes], at)
    return closes[i - 1][1] if i else None


def build(
    points: Sequence[EquityPoint], *, flows: Sequence[Flow], closes: Sequence[Close]
) -> list[HistoryRow]:
    """Chart rows from equity points, external flows and benchmark closes (all sorted by time).

    Flows before the first point are already in its equity. A step whose flow is larger than the
    whole account (inconsistent data) counts as a total loss rather than going negative.
    """
    rows: list[HistoryRow] = []
    if not points:
        return rows
    start = points[0].equity
    index = ONE
    peak = ZERO
    base: tuple[Decimal, Decimal] | None = None  # (growth, close) where the benchmark starts
    prev: EquityPoint | None = None
    for p in points:
        if prev is not None:
            step = ZERO
            if prev.equity > 0:
                step = max(
                    (p.equity - _flows_between(flows, prev.at, p.at)) / prev.equity - ONE, -ONE
                )
            index *= ONE + step
        growth = start * index
        # Drawdown is measured on the curve the chart draws (growth), so it is exactly 0 wherever
        # that line is at its peak; `start * index` rounds, and the bare index could disagree by
        # ~1e-28. With no starting equity the growth line is flat at 0, so use the index instead.
        level = growth if start > 0 else index
        peak = max(peak, level)
        drawdown = ONE - level / peak  # peak > 0: the first level is start > 0, or index 1
        close = _close_at(closes, p.at)
        if close is not None and base is None:
            base = (growth, close)
        bench = base[0] * close / base[1] if base is not None and close is not None else None
        rows.append(HistoryRow(p.at, p.equity, growth, bench, drawdown))
        prev = p
    return rows


def summarize(rows: Sequence[HistoryRow]) -> Summary:
    if not rows:
        return Summary(None, None, ZERO, ZERO, ZERO)
    first, last = rows[0], rows[-1]
    ret = last.growth / first.growth - ONE if first.growth > 0 else ZERO
    return Summary(first.equity, last.equity, ret, max(r.drawdown for r in rows), last.drawdown)


def daily_closes(points: Sequence[EquityPoint]) -> list[EquityPoint]:
    """The last point of each UTC day (long ranges don't need every 5-minute point)."""
    last: dict[date, EquityPoint] = {}
    for p in points:
        last[p.at.date()] = p
    return list(last.values())


def goal_progress(goal: Goal, rows: Sequence[HistoryRow], now: datetime) -> Progress | None:
    """Where you are against the path to your target (all history, returns excluding deposits)."""
    if not rows:
        return None
    elapsed = Decimal(int((now - rows[0].at).total_seconds())) / _SECONDS_PER_YEAR
    growth = ONE + goal.target_annual_return
    required = growth**elapsed - ONE
    actual = summarize(rows).return_ex_deposits
    target = (
        goal.starting_capital * growth**goal.horizon_years
        + goal.monthly_contribution * _MONTHS * goal.horizon_years
    )
    return Progress(
        elapsed_years=elapsed,
        required_return_to_date=required,
        actual_return_to_date=actual,
        on_track=actual >= required,
        target_value=target,
        equity=rows[-1].equity,
        current_drawdown=rows[-1].drawdown,
        max_drawdown=goal.max_drawdown,
    )


__all__ = [
    "Goal",
    "HistoryRow",
    "Progress",
    "Summary",
    "build",
    "daily_closes",
    "goal_progress",
    "summarize",
]
