# Day 8 — Execution & OMS (2026-12-05)

Spec: [008](../specs/008-execution-and-oms.md) (approved by you) · Branch: `feat/day-08-execution` (stacked on Day 7) · **Money path: please review this PR.**

## Done
- **`tradex-execution`** (new money-path package): validated order requests, forward-only state machine, deterministic client ids, banded limit entries with attached stops, `OrderManager` (idempotent submit, query-before-retry, no blind resubmits, risk-gate commit/release exactly once, rate limits, duplicate-entry guard, protective stops, restart recovery), reconciliation (positions + cash → `CapitalBook`), `BotSupervisor`, `SimulatedBroker`, `AlpacaBroker` (paper by default), key-permission check.
- **Risk:** new `reconciliation` breaker (halts entries, exits allowed; manual reset with a reason; survives restarts).
- **DB:** migration 0005: `orders` (unique client id), `fills` (unique fill id), `external_transfers`, `positions` view, `capital_ledger.seq/occurred_at`.
- **Engine:** `SqlOrderStore`, `SqlLedgerStore`, `SqlTransferLog`, `build_broker` (paper unless all three live switches), `pnpm broker-check`.
- **Flags:** `TRADEX_EXECUTION_LIVE_ENABLED=false`. Nothing can reach a live endpoint without live mode + confirmation + this flag.
- ADR 0003 accepted (research = sidecar, your proposal).

## Results
- Python **685 tests**, coverage **99.82%**, execution ≥ 98% per file (money-path gate 95% met), risk 100%; integration 6/6 (migration 0005 matches the models); mypy clean; import-linter 13 contracts kept; TS 24/24.
- Property tests (hypothesis) over random submit/fill/partial/cancel/expire/failure/lost-response/resubmit sequences: no overfill, no negative position, no duplicate submit of a client id the broker holds, every finished entry resolves its reservation exactly once.
- Mutation score: runs in CI (Linux); not measurable on Windows.
- **Bug found by the property test:** `cancel()` during a broker outage raised and wasn't counted on the error breaker. Fixed (returns `False`, records the error, emits `cancel_failed`), with a regression test.
- Not run against Alpaca (no keys). First paper session: `pnpm broker-check`, then confirm the key can't withdraw and one round-trip order.

## Refactor step
- HTTP status magic numbers → `httpx.codes` constants; cancel's OK codes named.
- Shared test rig moved into `tradex_execution.testing` (importable by engine tests).
- Property test split into a harness with one handler per event.
- `float(` removed from the rate limiter so the no-float scan has no exceptions.

## Next
Day 9: orchestrator (APScheduler jobs, research sidecar schedule, approval queue L0–L2, end-to-end paper test on the simulated broker).
