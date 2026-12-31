"""Backtest job: stored bars -> PriceSeries -> simulator -> metrics report (spec 003)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from tradex_backtest.metrics import Metrics, compute_metrics
from tradex_backtest.risk_sizer import RiskEngineSizer
from tradex_backtest.simulator import BacktestConfig, BacktestResult, Simulator
from tradex_backtest.sizing import EqualWeightSizer, Sizer
from tradex_core.market import InstrumentRef, Timeframe
from tradex_db.bar_store import SqlBarStore
from tradex_quant.regime import RegimeModel
from tradex_quant.series import PriceSeries
from tradex_quant.strategy import Strategy
from tradex_risk.limits import PRESETS, LossLimits, RiskLevel

FAR_PAST = datetime.fromisoformat("1970-01-01T00:00:00+00:00")
FAR_FUTURE = datetime.fromisoformat("2100-01-01T00:00:00+00:00")


@dataclass(frozen=True, slots=True)
class BacktestRequest:
    strategy: Strategy
    refs: Sequence[InstrumentRef]
    timeframe: Timeframe
    start: datetime
    cash: Decimal
    max_positions: int
    benchmark: InstrumentRef | None
    risk_level: RiskLevel | None = None  # None = equal weight; else size via the risk engine
    limits: LossLimits | None = field(default_factory=LossLimits)  # like a new bot; None = off


def load_series(
    store: SqlBarStore, refs: Sequence[InstrumentRef], timeframe: Timeframe
) -> dict[InstrumentRef, PriceSeries]:
    """All stored bars per instrument (history before the start date is indicator warm-up)."""
    out = {}
    for ref in refs:
        bars = store.read_bars(ref, timeframe, FAR_PAST, FAR_FUTURE)
        if bars:
            out[ref] = PriceSeries.from_bars(ref, timeframe, bars)
    return out


def load_required(
    store: SqlBarStore, refs: Sequence[InstrumentRef], timeframe: Timeframe
) -> dict[InstrumentRef, PriceSeries]:
    series = load_series(store, refs, timeframe)
    if not series:
        raise ValueError("no stored bars for the requested instruments (run backfill first)")
    return series


def backtest_config(
    store: SqlBarStore,
    series: Mapping[InstrumentRef, PriceSeries],
    *,
    cash: Decimal,
    benchmark: InstrumentRef | None,
    start: datetime | None,
    limits: LossLimits | None,
) -> BacktestConfig:
    """Stored venue rules, the regime filter when a benchmark has bars, the first decision."""
    specs = {ref: spec for ref in series if (spec := store.instrument_spec(ref)) is not None}
    bench = benchmark if benchmark in series else None
    return BacktestConfig(
        initial_cash=cash,
        specs=specs,
        benchmark=bench,
        regime_model=RegimeModel() if bench else None,
        start=start,
        limits=limits,
    )


def make_sizer(
    risk_level: RiskLevel | None, max_positions: int, limits: LossLimits | None
) -> Sizer:
    """A fresh sizer (the risk-engine sizer carries breaker state, so never share one)."""
    if risk_level is not None:
        return RiskEngineSizer(PRESETS[risk_level], limits=limits)
    return EqualWeightSizer(max_positions)


def run_backtest(store: SqlBarStore, req: BacktestRequest) -> tuple[BacktestResult, Metrics]:
    series = load_required(store, req.refs, req.timeframe)
    config = backtest_config(
        store,
        series,
        cash=req.cash,
        benchmark=req.benchmark,
        start=req.start,
        limits=req.limits,
    )
    sizer = make_sizer(req.risk_level, req.max_positions, req.limits)
    result = Simulator(req.strategy, series, config, sizer).run()
    return result, compute_metrics(result)


def format_backtest(result: BacktestResult, m: Metrics) -> str:
    pct = "{:+.2%}".format
    lines = [
        f"strategy {result.strategy_id}: {m.days} days, {m.trades} trades",
        f"  total return {pct(m.total_return)}   CAGR {pct(m.cagr)}"
        f"   max drawdown {pct(m.max_drawdown)}",
        f"  sharpe {m.sharpe:.2f}   sortino {m.sortino:.2f}   calmar {m.calmar:.2f}"
        f"   volatility {m.volatility:.1%}",
        f"  win rate {m.win_rate:.0%}   profit factor {m.profit_factor:.2f}"
        f"   avg trade {m.avg_trade:.2f}",
        f"  exposure {m.exposure:.0%}   turnover {m.turnover:.1f}x/yr   costs {m.costs:.2f}",
    ]
    reasons: dict[str, int] = {}
    for t in result.trades:
        reasons[t.exit_reason] = reasons.get(t.exit_reason, 0) + 1
    if reasons:
        lines.append("  exits: " + ", ".join(f"{k} {v}" for k, v in sorted(reasons.items())))
    lines.extend(f"  assumption: {a}" for a in result.assumptions)
    return "\n".join(lines) + "\n"
