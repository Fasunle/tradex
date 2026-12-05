"""Performance metrics from a backtest result (floats: statistics, ADR 0002)."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from datetime import date

import numpy as np

from tradex_backtest.simulator import BacktestResult, EquityPoint
from tradex_quant.series import FloatArray


@dataclass(frozen=True, slots=True)
class Metrics:
    total_return: float
    cagr: float
    volatility: float
    sharpe: float
    sortino: float
    max_drawdown: float  # negative fraction, e.g. -0.12
    calmar: float
    trades: int
    win_rate: float
    profit_factor: float  # inf when there are no losing trades
    avg_trade: float
    exposure: float  # share of time with money invested
    turnover: float  # traded notional / average equity, per year
    costs: float
    days: int

    def as_dict(self) -> dict[str, float | int]:
        return asdict(self)


def _daily(curve: list[EquityPoint]) -> list[tuple[date, float]]:
    """Last equity value per UTC date: one observation per day even with mixed calendars."""
    by_day: dict[date, float] = {}
    for p in curve:
        by_day[p.ts.date()] = float(p.equity)
    return sorted(by_day.items())


def max_drawdown(values: FloatArray) -> float:
    if len(values) == 0:
        return 0.0
    peaks = np.maximum.accumulate(values)
    return float(np.min(values / peaks - 1.0))


def _cagr(total: float, years: float) -> float:
    if total <= -1.0:
        return -1.0
    return (1.0 + total) ** (1.0 / years) - 1.0 if years > 0 else 0.0


def compute_metrics(result: BacktestResult) -> Metrics:
    days = _daily(result.equity_curve)
    initial = float(result.initial_cash)
    values = np.array([initial] + [v for _, v in days], dtype=np.float64)
    returns = values[1:] / values[:-1] - 1.0
    ppy = result.periods_per_year
    span = (days[-1][0] - days[0][0]).days + 1 if days else 0
    total = float(values[-1] / initial - 1.0)
    years = span / 365.25 if span else 0.0
    cagr = _cagr(total, years)
    std = float(returns.std(ddof=1)) if len(returns) > 1 else 0.0
    mean = float(returns.mean()) if len(returns) else 0.0
    downside = float(np.sqrt(np.mean(np.minimum(returns, 0.0) ** 2))) if len(returns) else 0.0
    mdd = max_drawdown(values)
    pnls = [float(t.pnl) for t in result.trades]
    wins = [p for p in pnls if p > 0]
    losses = [-p for p in pnls if p < 0]
    curve = result.equity_curve
    avg_equity = float(np.mean([float(p.equity) for p in curve])) if curve else initial
    return Metrics(
        total_return=total,
        cagr=cagr,
        volatility=std * math.sqrt(ppy),
        sharpe=mean / std * math.sqrt(ppy) if std > 0 else 0.0,
        sortino=mean / downside * math.sqrt(ppy) if downside > 0 else 0.0,
        max_drawdown=mdd,
        calmar=cagr / abs(mdd) if mdd < 0 else 0.0,
        trades=len(pnls),
        win_rate=len(wins) / len(pnls) if pnls else 0.0,
        profit_factor=(sum(wins) / sum(losses)) if losses else (math.inf if wins else 0.0),
        avg_trade=sum(pnls) / len(pnls) if pnls else 0.0,
        exposure=(sum(1 for p in curve if p.invested > 0) / len(curve)) if curve else 0.0,
        turnover=(
            float(result.traded_notional) / avg_equity / years
            if years > 0 and avg_equity > 0
            else 0.0
        ),
        costs=float(result.costs_paid),
        days=span,
    )
