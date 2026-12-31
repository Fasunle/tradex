# tradex-backtest

Event-driven backtester (spec [003](../../../ai-docs/specs/003-quant-and-backtester.md)). It runs the real `Strategy` objects from `tradex-quant`.

```
src/tradex_backtest/
├─ simulator.py   timeline, next-open fills, stops, time exits, Decimal accounting
├─ costs.py       CostModel: slippage + commission, amounts rounded against us at 10 decimals
├─ sizing.py      Sizer protocol + EqualWeightSizer
├─ risk_sizer.py  RiskEngineSizer: sizes through tradex-risk exactly like paper/live
├─ metrics.py     total return, CAGR, Sharpe, Sortino, max drawdown, Calmar, win rate, profit factor, ...
├─ sweep.py       parameter grids → metrics rows
├─ walkforward.py rolling train/test folds, out-of-sample stitching (spec 005)
└─ robustness.py  parameter heatmaps: plateau vs spike
```

## Timeline rules (no lookahead)
- A bar becomes known at `ts + step`. Decisions at time `t` only see bars known at `t`. This also keeps mixed calendars honest (stocks on weekdays, crypto daily).
- An order decided at `t` fills at the open of the instrument's first bar with `ts >= t`, with slippage and commission.
- Stops are checked from the entry bar on. A gap through the stop fills at the open.
- The measured period (equity curve, metrics) starts at the first decision; earlier bars are indicator warm-up.

## Money handling
Cash, fills, fees and P&L are `Decimal`. Fill prices and fees are rounded to 10 decimals **against us** (buys up, sells down, fees up). Property tests check that cash never goes negative and that final equity = initial cash + the sum of trade P&L, exactly.

Default costs (conservative): stocks 5 bps slippage, no commission; crypto 10 bps slippage + 25 bps commission per side.

## Sizing through the risk engine
`RiskEngineSizer(profile)` runs every entry through `tradex_risk.RiskEngine`: same checks, same limits, same rounding as paper and live. The simulator acts as one bot owning the account. Volatility is 20-bar realized volatility, liquidity the 20-bar average dollar volume (fewer bars → rejected). Breakers use the equity seen at each decision (peak, start of day, start of ISO week). A kill switch blocks new entries for the rest of the run; open positions keep their stops (flattening is the orchestrator's job in paper/live). Signals without a stop hint are rejected. CLI: `pnpm backtest --strategy trend_rotation --risk-level moderate`.

## Walk-forward validation
`walk_forward(factory, grid, series, config, wf=WalkForwardConfig(train_days=730, test_days=182), sizer_factory=...)` tunes every grid combination on each train window, runs the best one on the next unseen test window and stitches the test windows into one out-of-sample account (each fold starts at the previous fold's final equity). Judge strategies on `result.metrics` (out of sample), never on a full-history sweep. `heatmap(rows, x, y)` averages the objective over the other parameters and folds; `neighbour_ratio` near 100% means a plateau, far below means the best cell is luck. CLI: `pnpm walkforward --strategy trend_rotation --benchmark BTC/USD --out report.md`.

## Loss limits (spec 015)
`BacktestConfig(limits=LossLimits())` applies a bot's own stop, risk per trade, daily and maximum loss. The CLI does so by default. The bot's allocation is its highest equity so far. After the maximum loss it stays halted, because nobody resumes a backtest; the result's assumptions say when.
