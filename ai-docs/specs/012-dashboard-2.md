# 012 — Dashboard II: bots, live feed, analytics, crypto screen, capital, research, audit

Status: approved 2026-12-06 (D1–D6 as recommended; all of it, in stages) · Owner: Claude · Date: 2026-12-06 · **Money path: yes** (bot create/allocation/pause/flatten, halt/re-arm, capital page and simulated transfers, health suggestions) · **Security: yes** (live WebSocket in the browser, the API fetching public market data, CSV exports)

## Goal
Day 12 of doc 06: the rest of the dashboard on top of the Day 10 API and the Day 11 shell.
1. **Bots** overview and detail pages (doc 02 §3.9), with a live event feed and per-bot controls.
2. **Performance analytics** (doc 04 §7), with a 🟢🟡🔴 health panel per bot.
3. **Advanced crypto screen**: candles with entries, exits and stops; order book and depth; recent trades.
4. **Capital & payouts** (doc 09 §6).
5. **Research**, **backtest viewer**, **audit log**, and **kill-switch controls**.

As on Day 11, the dashboard shows what the API computes (Decimal strings) and sends commands. The engine does everything through the risk gate. Health statuses only *suggest*; nothing pauses a bot automatically.

## What exists and what's missing (explored 2026-12-06)
- **Already there:** API reads for bots, orders, fills, capital, ledger, transfers, research, scorecard, audit and the bot analytics from fills; every command (bots, controls, capital); `WS /ws/events`.
- **Checked live:** the Next.js `/api` rewrite **passes WebSocket upgrades through** to FastAPI (both direct and proxied handshakes reached FastAPI and got its 403 without a session). Live updates can use the same origin and cookie, with no new transport.
- **Checked live:** Alpaca's crypto order book, trades and 15-minute bars work **without keys**.
- **Missing data:** only daily bars are stored. There's no per-bot equity series (needed for health and the correlation matrix), and no stored backtest results (needed for the viewer and the drift bands). `publish_state` emits no event, so pages can't tell when state changes.
- **Local DB today:** 0 bots, 0 proposals, 0 fills, 3 equity points. Every page needs a good empty state, and there is no way to create a bot except the raw API.

## Decisions for you (recommendation first)
| # | Decision | Recommendation | Alternative |
|---|---|---|---|
| D1 | **Crypto market data for the screen** (candles below 1 day, order book, trades) | **The API fetches Alpaca's public crypto endpoints itself.** A small module `tradex_api/market.py` uses httpx, sends **no keys**, allows only crypto symbols in `instruments`, caches for 2 s and is rate-limited. The browser polls it every 2 s while the screen is open. There's no import exception: the API still never touches `tradex_data`'s keyed clients | (a) The browser calls Alpaca directly: CSP `connect-src` opens to a third party. (b) The engine collects and publishes books: real-time collection doesn't fit its 4 h cycle |
| D2 | **Health status per bot** (🟢 as backtested · 🟡 drifting · 🔴 broken · ⚪ not enough data) | Migration 0009 adds **`bot_daily_marks`** (bot, day, allocation, cumulative realized P&L, unrealized P&L). `publish_state` upserts today's row. Compare the bot's live cumulative return over *n* days with the distribution of *n*-day returns resampled from its strategy's walk-forward out-of-sample returns. ⚪ until 20 trading days. 🟢 at or above the 10th percentile; 🟡 between the 2.5th and 10th; 🔴 below the 2.5th, **or** live drawdown beyond the backtest's 95th-percentile max drawdown. Each status comes with a suggested action and reason ("consider pausing: −2.3σ over 34 days"). You decide | Compare trade-by-trade with the backtest's trades: needs ~30 trades before saying anything, which is weeks for a 4 h crypto bot |
| D3 | **Backtest results (viewer + drift bands)** | `pnpm walkforward` stores one snapshot **per strategy**, `walkforward:<strategy>`: OOS returns, the metrics, folds, parameter stability and run time. Latest run per strategy, no migration. The viewer shows it; D2 reads it. The goal wizard keeps reading `strategy_returns` (the latest run of any strategy) | A `backtest_runs` table keeping every run: history you don't need yet |
| D4 | **Analytics scope today** | Metrics: returns, risk, trade quality (win rate, profit factor, average R, expectancy, hold time), execution (slippage vs limit, fees, costs % of gross), attribution by bot, strategy and asset. Charts: equity + drawdown (reused), monthly-returns heatmap, R-multiple histogram, rolling Sharpe, exposure by market (bars rather than a treemap), and a strategy correlation matrix once two bots have 20 days. **Deferred:** MAE/MFE (needs intraday prices per trade) and the LLM-overlay counterfactual (needs prices for vetoed trades). Both are noted on the page | Everything in doc 04 §7 today: two more days of work |
| D5 | **Creating and editing bots in the UI** | **Yes:** a create-bot form and edits for allocation, autonomy and params, through the existing commands. Re-auth comes from the API. Without it you can't use the bots pages at all (0 bots) | Leave bot creation to the API until Day 13 |
| D6 | **Capital exports** | `GET /capital/export.csv?kind=transfers\|ledger\|realized` (session only; text/csv, formula-injection safe). The page notes that it isn't tax advice. Payout reminders are skipped: nothing schedules payouts yet | No exports until there's real money |

## Acceptance criteria
### Live updates (all pages)
- [x] A browser WebSocket client for `/api/ws/events`: it applies the snapshot and then events, resumes with `last_id`, reconnects with backoff, and shows a "reconnecting…" banner whenever it's not live (never stale data without the banner). Pages refresh their server data on relevant events.
- [x] The engine emits `state_published` after each `publish_state`, so open pages refresh when equity or positions change.

### Bots (`/bots`, `/bots/[id]`)
- [x] Overview: a card per bot with status (running / paused / halted / crashed + health dot), strategy, market, allocation used vs allocation, open positions, today's P&L, health, and pause/resume/flatten (flatten asks to confirm).
- [x] Detail: open positions (price, unrealized P&L, distance to stop as a %, time in trade, thesis link), pending orders, trade history (fills), decisions (proposals with research verdicts), the bot's own analytics, and a live event feed filtered to this bot.
- [x] Create bot (strategy, market, allocation, max positions, autonomy) and edit allocation, autonomy and params. Raises go through the re-auth dialog; the API and engine enforce the rest (allocations ≤ trading capital).

### Analytics (`/analytics`)
- [x] Health panel: a status per bot and per market (D2) with the suggested action and reason; current drawdown vs your limit; today's P&L vs the daily-loss breaker; goal progress (reused).
- [x] Metrics (D4), filterable by bot, market and range: computed in Python with Decimal; ratios as fixed-precision strings.
- [x] Charts (D4). Empty states say what's missing ("needs 20 days of a running bot", "run `pnpm walkforward --strategy …`").

### Crypto screen (`/crypto`, `/crypto/[symbol]`)
- [x] Candles at 15 m / 1 h / 1 d with an EMA and a volume pane (D1 for intraday, `bars` for daily), plus the bot's entry and exit fills as markers and live stop lines for open positions.
- [x] Order book (top 20 levels) with a depth chart, and recent trades, polled every 2 s while visible (paused in a background tab).
- [x] Open positions in that symbol with unrealized P&L (from engine state, labelled "as of") and the research thesis behind each.

### Capital (`/capital`)
- [x] Trading capital, vault and paid out (from `/capital`); time-weighted return excluding deposits (reused); total deposited vs withdrawn; sweep history (ledger rows of kind sweep); transfers; CSV exports (D6).
- [x] Paper mode only: simulated deposit and withdrawal forms (existing commands). In live mode the forms aren't rendered at all.

### Research, backtests, audit, controls
- [x] `/research`: reports list (verdict, conviction, date), report detail (reuses the Day 11 thesis view), scorecard table.
- [x] `/backtests`: the latest walk-forward per strategy (D3): OOS equity curve, metrics, folds, parameter stability.
- [x] `/audit`: paginated audit log with a "verify chain" button and its result.
- [x] Kill switch: a **Halt** button always visible in the shell (one confirm, never re-auth). Re-arm and reconciliation reset on `/controls`, with the breaker states (re-auth from the API).

## As built: deviations and deferrals (2026-12-06)
- **Charts without ECharts:** the monthly heatmap, exposure bars, correlation matrix and depth bars are plain HTML/CSS (accessible tables, no new dependency); candles, the backtest curve and rolling Sharpe use Lightweight Charts.
- **R-multiples deferred** with MAE/MFE: average R and the R histogram need each trade's stop at entry, which closed trades don't carry yet. Noted on the page.
- **Market paths** use `BTC-USD` (`/market/crypto/{pair}/candles|book|trades`) because `/` can't sit in a path segment; `GET /market/crypto` lists the allow-list.
- **Candles** poll every 15 s (1 d: 60 s); the book and trades every 2 s as specified.
- **Health per market** is the worst known status of its bots (unknown only if every bot is unknown).
- **Simulated transfers** show only when the engine publishes `simulated_transfers: true` (paper mode on the simulated broker). `pnpm engine` runs Alpaca paper, whose cash only Alpaca can change, so there the page explains how to reset the Alpaca paper balance instead (reconciliation books the difference).
- **Daily returns** are each day's change in (cumulative realized + unrealized P&L) over the previous day's allocation, so allocation changes aren't counted as performance; a day after a zero allocation has no return.

## Design
- **API:**
  - `market.py` + `GET /market/crypto/{symbol}/candles?tf=15m|1h|1d`, `/book`, `/trades` (D1).
  - `GET /analytics?bot=&range=` (metrics, attribution, charts data), `GET /analytics/health` (D2).
  - `GET /backtests`, `GET /backtests/{strategy}` (D3).
  - `GET /capital/export.csv` (D6).
  - `GET /bots/{id}/fills`, `/bots/{id}/proposals` if `/fills?bot_id=` doesn't cover them.
  - New pure modules: `analytics.py` (Decimal trade/return stats) and `drift.py` (bootstrap bands, fixed seed, floats for statistics only: ADR 0002).
- **Engine:**
  - `publish_state` upserts `bot_daily_marks` and emits `state_published`.
  - `pnpm walkforward` writes `walkforward:<strategy>`.
- **DB:** migration 0009 `bot_daily_marks` (`bot_id`, `day` composite PK, `NUMERIC(28,10)` money).
- **Web:**
  - Pages: `bots`, `bots/[id]`, `analytics`, `crypto`, `crypto/[symbol]`, `capital`, `research`, `research/[id]`, `backtests`, `audit`, `controls`.
  - Components per feature.
  - `lib/live.ts`: WebSocket client (a pure reducer plus a small hook).
  - Charts: Lightweight Charts (candles, lines) and ECharts (heatmap, histogram, correlation, depth) as doc 03 planned, loaded only on the pages that use them.
  - The CSP stays as is: same-origin `connect-src 'self'` covers `ws:` to the same host.

## Money impact
| What can go wrong | Worst case | Prevention |
|---|---|---|
| Wrong health status | You pause a good bot or keep a broken one | Statuses only suggest; ⚪ until 20 days; the source and the numbers behind the status are shown; property test: bands are ordered (p2.5 ≤ p10 ≤ median) and a live series drawn from the backtest is 🟢 most of the time |
| Double-click flatten or halt | Two commands | One idempotency key per click; the API returns the first command |
| Allocation raise without re-auth | Bigger losses | Enforced by the API and engine (Day 10); the UI only prompts |
| A simulated deposit in live mode | A fake ledger entry | The API refuses (paper only, Day 10); the UI doesn't render the forms |
| Stale positions/P&L shown as live | A bad manual decision | "As of" timestamps; the reconnecting banner; the `stale` flag from Day 10 |
| Wrong metric | A bad scaling decision | Decimal in Python; tests against hand-computed trades; property test: profit factor ≥ 0, win rate ∈ [0, 1], attribution sums to the total |

## Risks & security
- **WebSocket:** same origin, session cookie, and the existing Origin check (Day 10). The browser never sees a token.
- **Public market data (D1):** no keys are ever attached (a test asserts no Authorization header); symbol allow-list from `instruments`; response sizes capped; 2 s cache; per-session rate limit; failures return 503 and the screen says "market data unavailable". The data is shown, never used for trading.
- **CSV:** cells starting with `= + - @` are prefixed with `'` (formula injection); session required; nothing secret in the rows.
- **Untrusted text:** research text, bot params and audit payloads are rendered as text (JSON pretty-printed in `<pre>`), never HTML.

## Test plan
- **Python:**
  - `market.py` with a mock transport: no auth header, allow-list, cache, size cap, 503 on failure.
  - `analytics.py`: hand-computed trades plus property tests.
  - `drift.py`: deterministic, bands ordered, ⚪/🟢/🟡/🔴 thresholds, drawdown rule.
  - Endpoints: shapes, filters, CSV escaping.
  - Engine: daily marks upsert, `state_published`, per-strategy walk-forward snapshot.
  - Migration 0009 integration test.
- **TS (Vitest + Testing Library):**
  - Live reducer (snapshot, events, resume, resync, reconnect banner).
  - Bots cards and detail sections, the create/edit form with re-auth.
  - Analytics empty and full states, the crypto screen with mocked polling and visibility pause, capital paper vs live, audit verify, and halt confirm.
- **Run it:** API + engine + web against your paper account. Create a bot, watch the live feed, pause and flatten it, open the crypto screen for BTC/USD, and do a simulated deposit.

## Docs to update
Web README (pages, live client), API README (new endpoints), engine README (daily marks, `state_published`, walk-forward snapshot), doc 08 (public market data, CSV), CHANGELOG, progress note `day-12.md`.

## Out of scope
MAE/MFE and the LLM-overlay counterfactual (D4, later); payout reminders; live price streaming over the WebSocket (positions refresh with each published state, about once a minute); Telegram alerts (weeks 3–4); stocks candle screen (crypto first, as doc 06 says); mobile-specific layouts beyond responsive.
