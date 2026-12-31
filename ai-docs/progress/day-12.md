# Day 12 — Dashboard II (2026-12-06)

Spec: [012](../specs/012-dashboard-2.md) (D1–D6 approved as recommended) · Branch: `feat/day-12-dashboard` · **Money path + security: please review this PR.**

## Done
- **Live updates:**
  - One WebSocket per tab to `/api/ws/events` (same origin and session cookie). It resumes with `last_id`, reconnects with backoff and shows a "reconnecting…" banner whenever it isn't live.
  - The engine emits `state_published` after each publish. Pages refresh their server data on the events that matter to them.
- **Bots:**
  - Cards with status, a health dot, allocation used, P&L and pause/resume/flatten. Flatten asks to confirm.
  - The detail page shows positions (stop distance, time in trade, research), orders, fills, decisions, the bot's own numbers, its settings and a live feed filtered to the bot.
  - Create and edit bots. Raises go through the re-auth dialog. `new` and `strategies` are reserved bot names.
- **Health (D2):**
  - `bot_daily_marks` (migration 0009) is written by `publish_state`.
  - A bot's daily return is the change in (realized + unrealized P&L) over the previous day's allocation. It's compared with bootstrap bands drawn from the strategy's walk-forward returns (`drift.py`, fixed seed).
  - The result is 🟢🟡🔴⚪ per bot and per market (the worst known status), each with a suggested action and its reason. Suggestions only: nothing pauses a bot.
- **Backtests (D3):** `pnpm walkforward` stores `walkforward:<strategy>`. `/backtests` lists the latest run per strategy; the detail page shows the out-of-sample equity curve, metrics, folds and parameter stability.
- **Analytics (D4):** `GET /analytics?bot=&market=&range=`.
  - Metrics: trade quality, slippage vs limit, fees and costs share, returns from the daily marks, and attribution by bot, strategy, symbol and market.
  - Charts: monthly heatmap, rolling 30-day Sharpe, exposure by market, and bot correlation (once two bots share 20 days).
  - Money is Decimal; ratios are 6-place strings.
  - The page also shows drawdown and today's P&L against your limits, plus goal progress.
- **Crypto screen (D1):**
  - `market.py` calls Alpaca's public endpoints with no keys. Symbols must be in the `instruments` allow-list. Results are cached for 2 s, capped at 1 MB and limited to 180 requests a minute per session; any upstream trouble is a 503.
  - Daily candles come from our stored bars.
  - The web screen shows candles (15m/1h/1d) with EMA 20, volume, our fills as markers and stop lines; the order book with depth bars; and recent trades. Book and trades poll every 2 s, candles every 15 s, and polling stops in a background tab.
- **Capital (D6), research, audit, controls:**
  - Capital page with CSV exports (formula-injection safe, "not tax advice") and simulated transfers in paper mode only.
  - Research reports and the scorecard.
  - Audit log with "verify chain".
  - Re-arm and reconciliation reset. The Halt button is on every page.

## Deviations (also in the spec's "As built")
- No ECharts: the heatmap, correlation, exposure and depth views are HTML/CSS.
- R-multiples are deferred with MAE/MFE: a closed trade doesn't carry its stop at entry yet.
- Market paths use `BTC-USD`.

## Results
- `pnpm check` green:
  - Python: **1047 tests**, coverage **99.69%**, per-path gates OK. mypy clean (265 files); import-linter **16 contracts** kept. The API still imports only core and db, and never touches `tradex_data`'s keyed clients.
  - TS: web **272 tests** (100% lines, 96.9% branches); api-client **20 tests**.
- Property tests:
  - Analytics: realized P&L equals the sum of trades, win rate ∈ [0, 1], profit factor ≥ 0, and attribution sums to the total.
  - Daily returns over a fixed allocation add back up to the P&L.
  - Health bands are ordered, and a bot drawn from its own backtest is green most of the time.
- Security tests:
  - No Authorization or APCA header goes to Alpaca. Only allow-listed symbols are served.
  - Oversized, malformed or failing upstream responses give a 503. Polling is rate-limited per session.
  - CSV cells are escaped.
- Integration: **8/8** against local Postgres + Redis (migration 0009 round-trip).
- **Not run:** the live end-to-end check (below): it needs your TOTP login.

## Fix found while running it
- **Simulated transfers always failed on `pnpm engine`:** the capital page showed the forms in any paper mode. The engine runs Alpaca paper, though, whose cash only Alpaca can change, so it (correctly) refused every simulated transfer with "simulated transfers need paper mode with the simulated broker".
  - The engine now publishes `simulated_transfers` (`Runtime.simulates_transfers`, the same rule the command checks), and `/portfolio` passes it on (false when missing).
  - The page shows the forms only when the flag is true. On Alpaca paper it explains how to simulate a deposit instead: reset the paper balance on Alpaca, and reconciliation books the difference.
  - Regression tests on the engine, the API and the page.

- **Creating a bot with an allocation never asked for a code:** the API only refused commands that *always* need re-auth, so a bot with an allocation above $0, or a raise of allocation or autonomy, was queued and then refused by the engine ("re-authentication required"). The dashboard's code prompt only appears when the API asks, so you never saw it. The bots router now asks before queuing, comparing with the stored bot (an unknown bot counts as a raise); the engine still re-checks. Regression tests for create, allocation and autonomy (raise, same, cut).

## Added on request: delete a bot (spec 013, D1 archive)
- `DELETE /bots/{id}` → `delete_bot`. The engine refuses unless the bot is paused or halted with no position, working order or pending proposal; each refusal says what to do.
- On success the bot leaves the risk gate (its allocation is freed), the supervisor and the scheduler. It's archived as `deleted` (history keeps the name; the name can't be reused) or removed if nothing refers to it.
- Archived bots are hidden from `/bots`, the detail page (404), the analytics bot filter and health.
- Danger zone on `/bots/[id]`: disabled with the reason while the bot can't be deleted; type the name to confirm; back to `/bots` afterwards.
- No migration needed (`bot_status` is a plain `VARCHAR`).
- Tests: engine (every refusal, archive vs remove, crash-halted, DB-halted, the name can't be reused, restart), `BotBook.remove` plus a property test (allocated = the remaining bots ≤ trading capital), gate, supervisor, API (queues without re-auth, idempotent, CSRF, hidden and 404), web (blockers, type-to-confirm, refusal).

## Refactor step
- `bot_health.daily_pnl` (dated P&L with its allocation) is shared by health and analytics; `daily_returns` is built on it.
- One `stat()` turns every float statistic into a 6-place Decimal (health, backtests, analytics). In backtest metrics, counts stay whole numbers.
- The health model is named `PortfolioHealthOut` so it doesn't clash with the readiness `HealthOut` in OpenAPI.
- `usePoll` tags results with their key, so changing the timeframe starts clean without calling setState inside an effect.
- `SqlSnapshotStore.with_prefix` lists the per-strategy snapshots.

## For you to do
1. `pnpm dev:infra && pnpm db:migrate` (0009).
2. `pnpm dev:api`, `pnpm engine`, `pnpm dev:web`, and log in.
3. Create a bot on `/bots/new`, watch its live feed, then pause it and flatten it.
4. Open `/crypto/BTC-USD` (`pnpm backfill` first for the daily candles), and simulate a deposit by resetting your Alpaca paper balance; within 5 minutes it should appear on `/capital` as a deposit to the vault.
5. `pnpm walkforward --strategy trend_rotation` so `/backtests` and the health bands have data. Statuses stay ⚪ until a bot has 20 days of marks.

## Next
Day 13 (doc 06).
