# Day 4 — Risk engine, risk gate, bots & capital (2026-12-05)

Spec: [004](../specs/004-risk-engine-and-capital.md) (money path, approved by you 2026-12-05) · Branch: `feat/day-04-risk-engine` (stacked on Day 3)

## Done
- **`tradex-risk`** (new, money path): hard caps as code constants; Conservative/Moderate/Aggressive profiles validated against them (rejected, never clipped); kill switch from your stated max drawdown (80% of it); sizing = min of 11 limit values (risk per trade, volatility target, position, crypto, cluster, gross, **capital cap**, bot allocation, open positions, liquidity, cash) × conviction × drawdown cut, rounded down to the lot; 19 logged pre-trade checks; breakers (daily, weekly latch, cut ×0.5, kill latch, error halt) with written-reason resets; **exits always allowed**.
- **`RiskGate`**: one lock for all bots, atomic reservations (`evaluate_and_reserve` / `release` / `commit`), live feature flag `TRADEX_RISK_ENGINE_LIVE_ENABLED` (default off), allocations-above-capital guard.
- **Bots** (`BotBook`): allocations can never exceed trading capital.
- **Goal feasibility**: bootstrap Monte Carlo (fixed seed): probability of target, median / 95th-percentile drawdown, suggestions.
- **`tradex-capital`** (new, money path): append-only double-entry ledger, trading capital / vault / paid out, deposits into the vault, approval-gated cap raises, withdrawals (bigger than vault → lowers capital + alert), sweep rules on realized P&L (per-trade lock, ceiling, high-water mark, drawdown shrink, minimum).
- **Backtests size like live:** `RiskEngineSizer`, `pnpm backtest --risk-level moderate`.
- CI **mutation-testing job** (mutmut, Linux) + `scripts/check_mutation.py` (≥ 85%).

## Results
- Python: **483 tests**, coverage **99.97%**; `risk` and `capital` at **100% line + branch**; per-path gates OK; integration 6/6; ruff, mypy strict (113 files), import-linter (9 contracts, 2 new), bandit clean. TS 24/24.
- Property tests: random proposal sequences over random profiles/equity/capital never exceed any cap; exposure (holdings + reservations) ≤ trading capital; ledger groups sum to zero; balances never negative; profit locks ≤ realized gains (and ≤ the realized high-water mark). A spot check showed 86% of random proposals approved, so the invariants are exercised on real orders, not just rejections.
- Concurrency test: 40 threads, 10 bots, one stale snapshot → reservations alone keep the crypto cap, the bot allocations and trading capital.
- Real data (crypto BTC/ETH/SOL, 2022-01 → 2026-12, $10k, BTC regime filter), trend rotation:

| Sizing | Total return | Max DD | Sharpe | Trades | Costs |
|---|---|---|---|---|---|
| Equal weight, 3 positions (Day 3) | −8.0% | −38.3% | 0.01 | 35 | $546 |
| Risk engine, Moderate | +0.4% | −5.3% | 0.04 | 35 | $66 |
| Risk engine, Aggressive | −1.4% | −6.0% | −0.08 | 35 | $90 |

  The risk engine cut the drawdown by ~85%, mostly through the crypto allocation cap (10% / 20%). It doesn't create an edge: the strategy itself is still roughly flat. That's the Day 5 question.

## Refactor step
- Holdings and reservations go through one `exposure_of()` (the gate had its own copy of the arithmetic); `Reservation` moved to the model; `Exposure` uses empty read-only maps instead of `None`.
- Engine internals keyword-only; the stop check now validates the stop **after** tick rounding.
- Clearer weekly re-base after a reset.

## Decisions / notes
- **Mutation testing not run locally** (mutmut needs `fork()`, which Windows doesn't have). The first score comes from the PR's CI run; if it's below 85%, the surviving mutants get tests before merge.
- The ledger is in memory until the OMS persists it (Day 8).
- In backtests a kill switch blocks new entries; flattening is the orchestrator's job (Day 9).

## Next
Day 5: walk-forward validation, out-of-sample report, robustness heatmaps, factor IC; checkpoint review.
