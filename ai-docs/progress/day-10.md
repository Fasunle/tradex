# Day 10 — API (2026-12-06)

Spec: [010](../specs/010-api.md) · Branch: `feat/day-10-api` (stacked on Day 9) · **Money path + security: please review this PR.**

## Done
- **The API never trades:** state-changing requests become audited, idempotent rows in `engine_commands`; the engine runs them (every 2 s) through the approval queue, risk gate, OMS and capital book. A new import-linter contract keeps `tradex_api` on core + db only (no broker keys, orders, money paths or LLM).
- **Auth (doc 08 §2.3):** one user, argon2id password + TOTP (`pnpm api:create-user`, `pnpm api:generate-keys`); server-side sessions (only the hash stored; 30 min idle / 12 h absolute); lockout after 5 failures in 15 min, stored in the DB (failed re-auths count too); per-IP rate limit on `/auth/*`; TOTP replay guard; double-submit CSRF bound to the session; strict CORS; re-authentication (fresh code or within 5 min) for re-arm, reconciliation reset, cap raise, vault unlock and loosening goals. Raising autonomy or an allocation is checked by the engine against current values. Pause, flatten, reject, halt and lock never need re-auth.
- **Reads:** portfolio/positions (from the engine's state snapshot, with a `stale` flag), orders, fills, bots, proposals (pending first, with the research thesis), research reports and scorecard, capital balances/ledger/transfers, per-bot analytics from fills (Decimal), audit page + chain verify, goals.
- **Commands:** approve/reject; create/update/pause/resume/flatten bots; halt/re-arm/reconciliation reset; cap raise/vault unlock/lock; simulated deposit/withdrawal (paper only). `Idempotency-Key` replays return the first command; 5-minute expiry; results on `GET /commands/{id}` and as events.
- **WebSocket** `/ws/events`: origin + session check, snapshot → live events tagged with `bot_id`, resume from `last_id` or resync, pings, session re-checked every minute (without resetting its idle timer).
- **Engine:** `CommandProcessor`, `process_commands` and `publish_state` jobs, risk profile from stored goals, scorecard snapshot from the nightly run and `pnpm scorecard`, `bot_id` on the OMS `overfill`/`illegal_transition` alerts.
- **DB:** migration 0007 (`users`, `sessions`, `engine_commands`, `engine_snapshots`, `goals`, unique `audit_log.prev_hash` against chain forks).
- **Client:** `@tradex/api-client` regenerated; web app compiles.

## Results
- `pnpm check` green: Python **882 tests**, coverage **99.68%**, per-path gates OK (API 99%, engine/db/execution/risk files touched 98–100%); mypy clean (237 files); import-linter **16 contracts** kept; TS 24/24.
- Integration 7/7 against the local Postgres + Redis: migration 0007 matches the models; `RedisEventSource` reads what the engine writes.
- Property tests: a reference lockout model never sees a login while locked or a reused TOTP step; random command sequences (replays, waits, with/without re-auth) queue each key at most once, and always-sensitive commands are never queued without re-auth; DB command claims run a key at most once.
- Not run against Alpaca (no keys here). Mutation score: CI (Linux).

## Refactor step
- Login and re-auth: failure counters are committed before the error is raised (a rollback would have undone the lockout), and audit rows are written after the transaction.
- `Submit` dependency bundles session + CSRF + re-auth + idempotency key, so each command endpoint is one line.
- Asset class on `create_bot` fails closed on `fx` until FX lands (a failing test found it).
- WebSocket resume rule simplified to "oldest kept id ≤ last id" (Redis ids can jump).

## For you to do
- `pnpm api:generate-keys` → put the two values in `.env`, then `pnpm api:create-user --username <you>` and add the URI to your authenticator app.

## Next
Day 11: dashboard pages (login, overview, approvals, bots) on this API; the client wrapper gets cookies + CSRF.
