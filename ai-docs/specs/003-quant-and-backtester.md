# 003 — Quant library, strategies and backtester

Status: implemented (plan approval 2026-12-05) · Owner: Claude · Date: 2026-12-05 · Money path: no (simulated accounting only; real sizing is the risk engine, spec 004)

## Goal
Day 3 of doc 06. Indicators, price-based factor scores, a market regime model, the `Strategy` interface with the two MVP strategies (doc 02 §3.3), and an event-driven backtester that runs the same strategy code later used in paper and live trading, with realistic fills and costs.

## Acceptance criteria
- [x] **`tradex_quant`** (new package):
  - Indicators: SMA, EMA, RSI (Wilder), ATR, rolling z-score, realized volatility, n-bar return, 12-1 momentum, MA slope. No lookahead: a value at bar *t* uses bars ≤ *t* only (tested).
  - Factors (doc 05 §2, price-based only for now): momentum 12-1, trend (price vs 50/200 MA + slope), relative strength vs benchmark, volatility-adjusted return, volume accumulation, risk penalty. Cross-sectional percentile ranks 0–100 and a weighted composite. Fundamentals factors (earnings, quality, value) are left out until a fundamentals source exists.
  - Regime: risk-on/off from benchmark vs 200-bar MA and realized volatility, with an exposure multiplier (1.0 / 0.5).
  - `Signal`, `MarketContext`, `Strategy` protocol. Long-only (doc 06: no shorting in v1).
  - **Trend/momentum rotation:** every 5 bars, rank by 12-1 momentum the instruments above their 200-bar MA, hold the top N.
  - **Pullback mean reversion:** in an uptrend (above 200-bar MA), buy RSI(2) < 10; exit when close > 5-bar MA or RSI(2) > 70, or after the horizon.
- [x] **`tradex_backtest`** (new package):
  - Event-driven simulator: decisions at bar close, fills at the instrument's **next bar open** (no lookahead), slippage (bps) and commissions (bps + per-order minimum), stop-loss checks on later bars (gaps fill at the open), time-limit exits.
  - Mixed calendars (stocks on weekdays, crypto every day): each bar becomes known at `ts + step`, a conservative availability time, so no instrument sees another's future.
  - `Sizer` protocol. Day 3 ships an equal-weight sizer (target weight × equity × regime multiplier, rounded **down** to the lot step); the Day 4 risk engine plugs into the same protocol.
  - Accounting in `Decimal` (cash, fills, fees, P&L); cash can never go negative (property test).
  - Metrics: total return, CAGR, volatility, Sharpe, Sortino, max drawdown, Calmar, win rate, profit factor, average trade, exposure, turnover, costs, trade count.
  - Parameter sweep helper (grid over strategy params → metrics table).
- [x] **`apps/engine`**: `tradex-engine backtest` CLI on stored bars, printing the metrics.
- [x] Coverage ≥ 80% everywhere, all tests pass.

## Design
```
tradex_core ← tradex_quant (indicators, factors, regime, strategies)
            ← tradex_backtest (simulator, costs, metrics, sweep) → tradex_quant
apps/engine: db bars → DataFrames → backtest → report
```
- **numpy only, no pandas.** Windows Application Control on the dev machine blocks pandas' compiled window library (the import fails). numpy works, is lighter, and covers what we need (rolling windows via cumulative sums and `sliding_window_view`).
- Numeric policy: ADR 0002 (Decimal for amounts, float for statistics/indicators).
- Annualization: 252 bars/year for equities, 365 for crypto; a mixed portfolio uses 365.
- Backtest-only instrument rules: stored rules when known, otherwise conservative defaults (equities 1 share, crypto 0.0001), recorded in the report as assumptions.

## Implementation notes (2026-12-05)
- Fill prices and fees are rounded to 10 decimals against us. A property test found that unrounded Decimal products drift at the 28th digit, so cash and the sum of trade P&L didn't reconcile exactly.
- The equity curve starts at the first decision (regression test): including warm-up diluted CAGR.
- Shared test helpers live in `tradex_quant.testing` (two `tests` packages can't both be importable).
- `Strategy.id` is a read-only protocol property so strategies can define it as a class constant.

## Risks
- Lookahead bias → indicator tests compare full-series values with values computed on truncated history; fills always on a later bar.
- Overfitting → this spec only builds the tools; Day 5 adds walk-forward and reports only out-of-sample results.

## Test plan
Unit tests with hand-computed indicator values, no-lookahead tests, strategy signals on synthetic series, simulator scenarios (next-open fill, slippage/commission math, stop gap, time exit, mixed calendars, rounding down, insufficient cash), metrics on known curves, property tests (cash ≥ 0, equity = cash + positions).

## Out of scope
vectorbt (the sweep helper covers parameter grids without the numba dependency; revisit if speed is a problem), intraday strategies, shorting, fundamentals factors.
