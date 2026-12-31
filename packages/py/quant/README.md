# tradex-quant

Pure quant code (spec [003](../../../ai-docs/specs/003-quant-and-backtester.md)): no I/O, no database, no broker. The same objects run in backtests, paper and live trading.

```
src/tradex_quant/
├─ series.py              PriceSeries: float arrays for analytics + the exact Decimal bars; availability times
├─ indicators.py          SMA, EMA, RSI (Wilder), ATR, z-score, rolling std, returns, 12-1 momentum, realized vol, MA slope
├─ factors.py             price-based factor values, percentile ranks, weighted composite with a volatility penalty
├─ analysis.py            factor study: rank IC per date, t-stat, hit rate, quantile spreads (spec 005)
├─ regime.py              risk-on/off from the benchmark's trend and volatility (exposure 1.0 / 0.5)
├─ strategy.py            Signal, MarketContext, Strategy protocol (signals, never orders; long-only), Explains (why an instrument isn't a buy)
├─ strategies/
│  ├─ trend_rotation.py   weekly: top-N by 12-1 momentum among assets above their 200-bar average
│  └─ mean_reversion.py   RSI(2) pullbacks in an uptrend; exit on reversion, RSI high or time
└─ testing.py             synthetic series + scripted strategy for tests (not used in production)
```

## Rules
- **numpy only.** pandas is blocked on the dev machine (Windows Application Control), and numpy covers what we need.
- **No lookahead.** Every indicator is causal; a property test checks that appending data never changes earlier values.
- **Floats for statistics, Decimal for amounts** (ADR 0002). A strategy's stop hint crosses the boundary once via `stop_below()`.
- Unknown regime (too little benchmark history) counts as **risk-off**.
