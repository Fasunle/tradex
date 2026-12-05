# Day 3 — Quant library & backtester (2026-12-05)

Spec: [003](../specs/003-quant-and-backtester.md) · ADR: [0002 numeric policy](../adr/0002-numeric-policy.md) · Branch: `feat/day-03-quant-backtest`

## Done
- **`tradex-quant`** (new): causal indicators (SMA, EMA, RSI, ATR, z-score, realized vol, 12-1 momentum, MA slope), price-based factor scores with percentile ranks and a volatility penalty, regime model (risk-off halves exposure; unknown counts as risk-off), `Strategy` interface, **trend/momentum rotation** and **pullback mean reversion**.
- **`tradex-backtest`** (new): event-driven simulator (no lookahead, next-open fills, slippage + commission, stops with gap handling, time exits, mixed stock/crypto calendars), Decimal accounting, `Sizer` protocol for the Day 4 risk engine, metrics, parameter sweeps.
- **`pnpm backtest`** on stored bars; `pnpm backfill --full` to extend history (BTC/ETH since 2021, SOL since 2021-03).

## Results
- Python: **282 tests**, coverage **99.96%**, per-path gates OK; integration 6/6; ruff, mypy strict (85 files), import-linter (7 contracts, 2 new: quant stays pure, backtest never touches live data/db) clean.
- **First real backtests** (crypto only, BTC/ETH/SOL, 2022-01 → 2026-12, $10k, 3 positions, BTC regime filter, conservative crypto costs):

| Strategy | Total return | CAGR | Max DD | Sharpe | Trades | Costs |
|---|---|---|---|---|---|---|
| Trend rotation | −8.0% | −1.7% | −38.3% | 0.01 | 35 | $546 |
| Pullback MR | −13.7% | −3.0% | −15.4% | −0.34 | 113 | $1,641 |

  Read with care: in-sample, only 3 coins, default parameters, no stocks yet. Costs eat most of mean reversion's edge (0.70% per round trip on crypto). Walk-forward and the go/no-go are Day 5.

## Bugs found by tests
- Decimal drift at the 28th digit broke exact cash/P&L reconciliation (property test) → amounts rounded to 10 decimals, against us.
- Warm-up bars were counted in the metrics period, diluting CAGR (regression test).
- A total-loss curve crashed turnover (division by zero).
- `backtest` on a timeframe without stored bars printed a traceback (regression test).

## Refactor step
- Closed-form "largest affordable quantity" replaced a trimming loop in the simulator.
- Shared test helpers moved to `tradex_quant.testing` (removed duplication between the two packages).
- Trend rotation rewritten without an untyped helper; PEP 695 generics in factors; unused ignores removed.

## Decisions / notes
- **numpy instead of pandas:** Windows Application Control blocks pandas' compiled window library on this machine.
- vectorbt left out (numba dependency); the sweep helper covers parameter grids.
- Fundamentals factors wait for a fundamentals data source.

## Next
Day 4: risk engine (money path: spec + your approval first).
