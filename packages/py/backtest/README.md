# tradex-backtest

Event-driven backtester (spec [003](../../../ai-docs/specs/003-quant-and-backtester.md)). It runs the real `Strategy` objects from `tradex-quant`.

```
src/tradex_backtest/
├─ simulator.py   timeline, next-open fills, stops, time exits, Decimal accounting
├─ costs.py       CostModel: slippage + commission, amounts rounded against us at 10 decimals
├─ sizing.py      Sizer protocol + EqualWeightSizer (the Day 4 risk engine plugs in here)
├─ metrics.py     total return, CAGR, Sharpe, Sortino, max drawdown, Calmar, win rate, profit factor, ...
└─ sweep.py       parameter grids → metrics rows
```

## Timeline rules (no lookahead)
- A bar becomes known at `ts + step`. Decisions at time `t` only see bars known at `t`. This also keeps mixed calendars honest (stocks on weekdays, crypto daily).
- An order decided at `t` fills at the open of the instrument's first bar with `ts >= t`, with slippage and commission.
- Stops are checked from the entry bar on. A gap through the stop fills at the open.
- The measured period (equity curve, metrics) starts at the first decision; earlier bars are indicator warm-up.

## Money handling
Cash, fills, fees and P&L are `Decimal`. Fill prices and fees are rounded to 10 decimals **against us** (buys up, sells down, fees up). Property tests check that cash never goes negative and that final equity = initial cash + the sum of trade P&L, exactly.

Default costs (conservative): stocks 5 bps slippage, no commission; crypto 10 bps slippage + 25 bps commission per side.
