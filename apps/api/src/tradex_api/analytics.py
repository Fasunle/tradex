"""Performance analytics (spec 012 D4, doc 04 §7): pure functions over trades, daily P&L and
positions.

Money stays ``Decimal``; ratios are 6-place ``Decimal`` strings, hold times 2 places and slippage
in basis points to 2 places. Return statistics (volatility, Sharpe, correlation) are computed in
floats (ADR 0002) from Decimal P&L and handed back as Decimals. A day is a calendar day, so
annualising uses 365.

Not here yet (noted on the page): MAE/MFE, which needs intraday prices per trade, and the LLM
overlay counterfactual, which needs prices for vetoed trades.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Final

import numpy as np

from tradex_api.bot_health import DayPnl, stat
from tradex_api.drift import max_drawdown
from tradex_api.schemas import FillOut, PositionOut
from tradex_api.trades import ClosedTrade

ZERO: Final = Decimal(0)
SIX: Final = Decimal("0.000001")
TWO: Final = Decimal("0.01")
BPS: Final = Decimal(10_000)
DAYS_PER_YEAR: Final = 365
ROLLING_WINDOW: Final = 30
MIN_CORRELATION_DAYS: Final = 20


def _ratio(part: Decimal, whole: Decimal) -> Decimal | None:
    return (part / whole).quantize(SIX) if whole != 0 else None


@dataclass(frozen=True, slots=True)
class TradeStats:
    trades: int
    wins: int
    losses: int
    win_rate: Decimal | None
    realized_pnl: Decimal
    gross_profit: Decimal
    gross_loss: Decimal  # positive
    profit_factor: Decimal | None  # None without a losing trade (undefined, not infinite)
    average_win: Decimal | None
    average_loss: Decimal | None  # negative
    expectancy: Decimal | None  # average P&L per trade
    average_hold_hours: Decimal | None
    fees: Decimal  # exit fees of these trades (entry fees are in their cost)
    costs_share: Decimal | None  # fees / P&L before fees


def trade_stats(trades: Sequence[ClosedTrade]) -> TradeStats:
    """Trade quality from closed trades (one per exit order)."""
    pnls = [t.pnl for t in trades]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]
    profit, loss = sum(wins, ZERO), -sum(losses, ZERO)
    total = sum(pnls, ZERO)
    fees = sum((t.fees for t in trades), ZERO)
    holds = [
        Decimal((t.closed_at - t.opened_at).total_seconds()) / 3600
        for t in trades
        if t.opened_at is not None
    ]
    n = len(trades)
    return TradeStats(
        trades=n,
        wins=len(wins),
        losses=len(losses),
        win_rate=_ratio(Decimal(len(wins)), Decimal(n)),
        realized_pnl=total,
        gross_profit=profit,
        gross_loss=loss,
        profit_factor=_ratio(profit, loss),
        average_win=profit / len(wins) if wins else None,
        average_loss=-loss / len(losses) if losses else None,
        expectancy=total / n if n else None,
        average_hold_hours=(sum(holds, ZERO) / len(holds)).quantize(TWO) if holds else None,
        fees=fees,
        costs_share=_ratio(fees, abs(total + fees)) if n else None,
    )


def slippage_bps(fills: Iterable[tuple[FillOut, Decimal | None]]) -> tuple[Decimal | None, int]:
    """Average fill price vs the order's limit, in basis points (positive = worse than the
    limit), and how many fills it covers. Fills without a usable limit are skipped."""
    values = [
        ((f.price - limit) if f.side == "buy" else (limit - f.price)) / limit * BPS
        for f, limit in fills
        if limit is not None and limit > 0
    ]
    if not values:
        return None, 0
    return (sum(values, ZERO) / len(values)).quantize(TWO), len(values)


@dataclass(frozen=True, slots=True)
class Slice:
    key: str
    pnl: Decimal
    trades: int


def attribution(trades: Iterable[ClosedTrade], key: Callable[[ClosedTrade], str]) -> list[Slice]:
    """Realized P&L and trade count per key (bot, strategy, symbol, market), by key."""
    pnl: dict[str, Decimal] = defaultdict(lambda: ZERO)
    count: dict[str, int] = defaultdict(int)
    for t in trades:
        k = key(t)
        pnl[k] += t.pnl
        count[k] += 1
    return [Slice(k, pnl[k], count[k]) for k in sorted(pnl)]


def combine(days: Iterable[DayPnl]) -> list[tuple[date, float]]:
    """One return per day across bots: their P&L over their allocations (days with nothing
    allocated are skipped)."""
    pnl: dict[date, Decimal] = defaultdict(lambda: ZERO)
    alloc: dict[date, Decimal] = defaultdict(lambda: ZERO)
    for d in days:
        pnl[d.day] += d.pnl
        alloc[d.day] += d.allocation
    return [(day, float(pnl[day] / alloc[day])) for day in sorted(pnl) if alloc[day] > 0]


@dataclass(frozen=True, slots=True)
class ReturnStats:
    days: int
    total_return: Decimal | None
    volatility: Decimal | None  # annualised
    sharpe: Decimal | None  # annualised, no risk-free rate
    max_drawdown: Decimal | None


def _sharpe(returns: Sequence[float]) -> float | None:
    sd = float(np.std(returns, ddof=1))
    return float(np.mean(returns)) / sd * math.sqrt(DAYS_PER_YEAR) if sd > 0 else None


def return_stats(returns: Sequence[float]) -> ReturnStats:
    if not returns:
        return ReturnStats(0, None, None, None, None)
    total = float(np.prod(np.asarray(returns) + 1) - 1)
    many = len(returns) > 1
    vol = float(np.std(returns, ddof=1)) * math.sqrt(DAYS_PER_YEAR) if many else None
    return ReturnStats(
        days=len(returns),
        total_return=stat(total),
        volatility=stat(vol),
        sharpe=stat(_sharpe(returns)) if many else None,
        max_drawdown=stat(max_drawdown(returns)),
    )


def monthly(dated: Iterable[tuple[date, float]]) -> list[tuple[str, Decimal]]:
    """Compounded return per calendar month ("YYYY-MM"), oldest first."""
    growth: dict[str, float] = defaultdict(lambda: 1.0)
    for day, r in dated:
        growth[f"{day:%Y-%m}"] *= 1 + r
    return [(m, stat(g - 1) or ZERO) for m, g in sorted(growth.items())]


def rolling_sharpe(
    dated: Sequence[tuple[date, float]], window: int = ROLLING_WINDOW
) -> list[tuple[date, Decimal]]:
    """Annualised Sharpe of each trailing ``window`` days (days without variance are skipped)."""
    out: list[tuple[date, Decimal]] = []
    for i in range(window - 1, len(dated)):
        s = _sharpe([r for _, r in dated[i - window + 1 : i + 1]])
        value = stat(s)
        if value is not None:
            out.append((dated[i][0], value))
    return out


def correlation(
    series: Mapping[str, Mapping[date, float]], min_days: int = MIN_CORRELATION_DAYS
) -> tuple[list[str], list[list[Decimal | None]]] | None:
    """Pairwise correlation of daily returns over the days all series share; None with fewer
    than two series or ``min_days`` shared days. A series without variance correlates to None."""
    names = sorted(series)
    if len(names) < 2:  # noqa: PLR2004
        return None
    shared = sorted(set.intersection(*(set(series[n]) for n in names)))
    if len(shared) < min_days:
        return None
    rows = [[series[n][d] for d in shared] for n in names]
    matrix: list[list[Decimal | None]] = []
    for a in rows:
        line: list[Decimal | None] = []
        for b in rows:
            if np.std(a) == 0 or np.std(b) == 0:
                line.append(None)
            else:
                line.append(stat(float(np.corrcoef(a, b)[0, 1])))
        matrix.append(line)
    return names, matrix


@dataclass(frozen=True, slots=True)
class Exposure:
    market: str
    value: Decimal
    share: Decimal | None


def exposure(positions: Iterable[PositionOut]) -> list[Exposure]:
    """Open positions' value per market, at the last price (cost when the price is unknown)."""
    value: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for p in positions:
        value[p.asset_class] += p.quantity * (
            p.last_price if p.last_price is not None else p.average_price
        )
    total = sum(value.values(), ZERO)
    return [Exposure(m, v, _ratio(v, total)) for m, v in sorted(value.items())]


__all__ = [
    "Exposure",
    "ReturnStats",
    "Slice",
    "TradeStats",
    "attribution",
    "combine",
    "correlation",
    "exposure",
    "monthly",
    "return_stats",
    "rolling_sharpe",
    "slippage_bps",
    "trade_stats",
]
