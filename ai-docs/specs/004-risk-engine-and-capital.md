# 004 — Risk engine, risk gate, bots and capital

Status: implemented 2026-12-05 (approved by the user 2026-12-05) · Owner: Claude · Date: 2026-12-05 · **Money path: yes** (doc 10 §2a)

## Goal
Day 4 of doc 06. A deterministic risk engine that turns your goals into limits the bot mechanically can't break (doc 04), a serialized risk gate so many bots trading at once can never exceed a limit together (doc 02 §3.9), and capital accounting with the capital cap, profit vault and sweep rules (doc 09).

## Acceptance criteria
### `tradex_risk` (new package, money path)
- [x] **Hard caps in code** (doc 04 §2 last column), immutable. Profiles (Conservative / Moderate / Aggressive / custom) are validated against them: a profile value above a cap is rejected, never clipped silently.
- [x] **Goals → profile:** risk level preset + your stated max drawdown. The kill-switch drawdown = min(preset, 80% of your stated max drawdown, hard cap), so the bot stops before your tolerance.
- [x] **Position sizing** = the minimum of (doc 04 §3):
  1. risk-based: `risk capital × risk per trade / (entry − stop)`;
  2. volatility target: the position's volatility contribution ≤ its share of the volatility budget;
  3. concentration: single position %, crypto allocation %, correlated cluster %, gross exposure %;
  4. **capital cap:** total exposure (positions + reservations + this order) ≤ trading capital;
  5. **bot allocation:** the bot's exposure + this order ≤ the bot's allocation; bot positions ≤ its max;
  6. liquidity: ≤ 1% of 20-day average dollar volume;
  7. conviction: × quant strength × LLM factor (confirm 1.0, downsize 0.5, veto 0). The LLM can only reduce;
  8. cash available (no margin).
  Then rounded **down** to the lot step. Below the venue's minimum quantity/notional → rejected.
- [x] **Pre-trade checks** (all logged with pass/fail and detail): instrument has trading rules (unknown → reject), data fresh, price within the fat-finger band of the last price, stop below entry (long-only), not excluded, min price, daily order count, no duplicate open order, cash, circuit breakers.
- [x] **Circuit breakers:** daily loss → no new entries today; weekly loss → no entries until manually reset; drawdown ≥ cut level → sizes × 0.5; drawdown ≥ kill level → **kill** (flatten + halt, manual restart with a written reason); too many errors → halt.
- [x] **Exits are always allowed**, even when breakers are tripped or the kill switch is active: they only reduce risk. Entries fail closed.
- [x] **Risk gate:** one serialized gate (lock) for all bots. `evaluate_and_reserve` atomically checks limits against positions **plus open reservations** and reserves capital/exposure; `release` on rejection/cancel; `commit` on fill. Concurrency test: many threads firing at once never exceed any limit.
- [x] **Bots:** strategy × market × allocation with their own limits; the sum of bot allocations can never exceed trading capital.
- [x] **Goal feasibility + Monte Carlo** (doc 04 §1): bootstrap daily returns, probability of reaching the target, median and 95th-percentile max drawdown, suggestions when the goal is unrealistic. Fixed seed.
- [x] **Feature flag:** `TRADEX_RISK_ENGINE_LIVE_ENABLED` (default false). In live mode with the flag off, the gate rejects every entry. Paper/backtest always use the engine.
- [x] Backtest integration: a `RiskEngineSizer` so backtests size exactly like paper/live.

### `tradex_capital` (new package, money path)
- [x] Balances per venue derived from an **append-only, double-entry ledger** (every movement group sums to zero): trading capital, vault, paid out.
- [x] **Sweep rules** on realized P&L only: per-trade profit lock %, capital ceiling, high-water mark, drawdown shrink, minimum sweep.
- [x] Raising trading capital / unlocking the vault needs an approver (re-authentication is wired in the API on Day 10). Lowering the cap or locking more is always allowed.
- [x] Withdrawals larger than the vault lower trading capital to match and raise an alert flag.

### Quality (money-path bar)
- [x] Coverage ≥ 95% line + branch for `risk` and `capital`. mypy strict.
- [x] Property tests (hypothesis): no sequence of proposals produces an order above any cap; total exposure ≤ trading capital; ledger groups sum to zero; balances never negative; sweeps never touch unrealized P&L.
- [ ] Mutation testing (mutmut) ≥ 85% on `risk` and `capital`: CI job (Linux) and gate script added. mutmut doesn't run on Windows, so the first score comes from the PR's CI run.

## Design
```
tradex_core ← tradex_risk (caps, profiles, sizing, checks, breakers, gate, feasibility)
            ← tradex_capital (ledger, balances, sweeps)
tradex_backtest → tradex_risk (RiskEngineSizer)
```
- All amounts `Decimal`/`Money`; statistics (volatility, Monte Carlo) float (ADR 0002).
- **Risk capital** for % limits = min(trading-bucket equity, trading capital). Bot limits use the bot's allocation.
- The engine is pure: inputs (proposal, portfolio snapshot, market info, profile) → decision (quantity, stop, rule results). The gate is the only stateful part (reservations behind a lock).
- The ledger is in-memory in this spec (pure domain); persisting it to the existing append-only `capital_ledger` table comes with the OMS on Day 8.

## Money impact
| What can go wrong | Worst case | Prevention |
|---|---|---|
| Sizing bug creates an oversized order | Loss far above risk per trade | Size = minimum of 8 limits; hard caps in code; property test over random inputs; rounding down |
| Two bots pass checks at the same time | Combined exposure above a limit | Serialized gate with atomic reservations; concurrency test |
| Stale or bad price | Wrong size / fat-finger order | Data-freshness and price-band checks reject |
| Unknown venue rules | Order rejected by broker or wrong size | No rules → reject (fail closed) |
| Breaker bug lets entries through after big losses | Drawdown beyond tolerance | Breakers evaluated on every entry; kill latches until manual reset; tests per breaker |
| Breaker blocks exits | Can't cut a losing position | Exits always allowed (tested) |
| Vault money traded | Profits put back at risk | Exposure capped by trading capital, which excludes the vault; property test |
| LLM increases size | Risk above quant cap | LLM factor ≤ 1, validated |

## Test plan
Unit tests per rule and breaker; property tests for the invariants above; concurrency test (threads) on the gate; goal-feasibility tests with fixed seeds; backtest with the risk sizer.

## Out of scope
Persisting the ledger and reservations (Day 8), API/re-authentication (Day 10), earnings blackout (needs an earnings calendar; Day 6), sector data for equities (clusters are configured per instrument for now; crypto counts as one cluster).

## Implementation notes (2026-12-05)
- Packages: `packages/py/risk` (`tradex_risk`), `packages/py/capital` (`tradex_capital`). Import contracts: both depend on core only and are independent of each other.
- Volatility limit: per-position volatility budget = `vol_target / √max_open_positions` (equal risk budget, assumes uncorrelated positions); notional ≤ risk capital × budget / asset volatility.
- Equities have no class cap beyond gross exposure; crypto uses `max_crypto`. Crypto counts as one cluster; equities default to their own cluster until sector data arrives.
- Conviction also includes the regime multiplier (risk-off 0.5), so the regime filter works the same in backtests and live.
- A stop that rounds (toward the entry) to the entry price or above fails `stop_valid`.
- Breakers keep their own drawdown peak; a restart re-bases it to equity at restart (otherwise the kill switch would fire again at once). A weekly reset re-bases the rest of that week the same way.
- Sum of bot allocations above trading capital (e.g. after you lower the cap) blocks entries until the bots are shrunk. Lowering the cap itself is never refused.
- Capital: deposits land in the vault; HWM is tracked on cumulative realized P&L; sweeps round down to the cent; a loss larger than trading capital is refused as a reconciliation error.
- Backtests: `RiskEngineSizer`; `pnpm backtest --risk-level`. Trend rotation (crypto, 2022→2026, moderate): max drawdown −5.3% vs −38.3% with equal weight; return ≈ flat (crypto capped at 10% of capital).
