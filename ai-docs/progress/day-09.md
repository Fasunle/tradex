# Day 9 — Orchestrator & scheduler (2026-12-05)

Spec: [009](../specs/009-orchestrator.md) (approved by you) · Branch: `feat/day-09-orchestrator` (stacked on Day 8) · **Money path: please review this PR.**

## Done
- **`tradex-orchestrator`** (new money-path package): fusion of signals + the latest stored research (confirm / downsize / veto; the LLM can only reduce size; exits never blocked), autonomy L0–L2 per bot, approval queue holding risk reservations (fresh-price band check → `stale`, expiry 4 h / 1 h crypto, restart expiry), `TradingCycle`, portfolio snapshot from our own orders.
- **Engine:** `pnpm engine` with APScheduler jobs (crypto every 4 h, equities 09:35 ET, OMS sync 1 min, reconciliation 5 min, approval expiry 1 min, research nightly 19:00 as the sidecar, daily summary 16:15), Redis event stream `tradex:events` (degrades to log-only), `StoreMarketView` (live latest trade, last-close fallback, regime from a benchmark), DB stores for approvals/reports/bots.
- **DB:** migration 0006 `proposals`; `bots.allocation` exact numeric.
- **Data:** `AlpacaMarketData.latest_price` (stocks + crypto).
- **Backtest:** `market_info` made public so paper and backtest size from the same inputs.

## Results
- Python **739 tests**, coverage **99.78%**; orchestrator 98–100% per file (money gate 95% met); engine new modules 98–100%; integration 6/6 (migration 0006 matches the models); mypy clean; import-linter **15 contracts** kept (orchestrator imports core/quant/risk/execution only; nothing below imports it); TS 24/24.
- End-to-end paper tests: L2 entry → fill → stop at the broker → clean reconciliation; L1 queued → approve → fill; reject and expiry release the reservation; vetoed symbols never reach the gate; a raising bot is halted while the others trade; engine runtime on SQLite: L2 cycle places a protected order, L1 queues, restart expires the pending proposal.
- Property tests: random propose/approve/reject/expire/restart sequences never leave a reservation open for a finished proposal, never release twice, never submit for a non-approved proposal; the verdict factor never exceeds 1.
- Mutation score: CI (Linux).
- Not run against Alpaca or Redis (no keys/services here).

## Refactor step
- `market_info` extracted from the backtest sizer and shared.
- `ApprovalQueue.approve` split (`_prepare`), cycle state bundled in `_Run`, CLI `main` split into dispatch helpers.
- Market view fails closed on instruments the store doesn't know (found while testing).
- Tests: shared fixtures (`seed`, `Feed`, `FakeScheduler`) for the engine wiring.

## Next
Day 10: API (auth, approvals endpoints, WebSocket from the event stream, regenerate the TS client).
