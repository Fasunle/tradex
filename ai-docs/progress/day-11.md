# Day 11 — Dashboard I (2026-12-06)

Spec: [011](../specs/011-dashboard-1.md) (D1–D5 approved as recommended) · Branch: `feat/day-11-dashboard` · **Money path + security: please review this PR.**

## Done
- **Auth in the browser:**
  - `/login` (password + TOTP; `next` accepted only as a same-site path), sign-out in the shell.
  - A re-auth dialog: on "re-authentication required" it asks for a code and retries with `X-Reauth-TOTP` and the **same** idempotency key.
  - `src/proxy.ts` sends pages without a session to `/login`; a 401 from the API does too.
- **Same-origin API (D1):** `next.config.ts` rewrites `/api/*` to FastAPI. The API trusts `X-Forwarded-For` only from `TRADEX_TRUSTED_PROXIES`, so the per-IP rate limit sees the real client.
- **CSP per request:** `script-src 'self'` + nonce + the pinned hash of the prerendered shell's one inline script. No `'strict-dynamic'`: it would block the prerendered chunks. Checked against `next start`: every script on `/login`, `/`, `/proposals` and `/settings/goals` is allowed.
- **shadcn/ui** (dark theme): button, input, label, table, badge, tabs, checkbox, skeleton, dialog.
- **Goal & risk wizard** (`/settings/goals`):
  - Four steps: capital → target/horizon → drawdown + risk level, with each level's limits from `GET /goals/limits` → review.
  - The review shows the feasibility estimate and its source: the walk-forward `strategy_returns` snapshot (D3), or a labelled SPY proxy.
  - An unrealistic goal needs "I understand the estimate". The goals audit row records the estimate.
- **Overview** (`/`):
  - Cards: equity, cash, trading capital, exposure %, P&L today/total; stale, halted and "waiting for the engine" states.
  - Chart: equity vs benchmark + drawdown, 1W–All (Lightweight Charts).
  - Goal progress: time-weighted return excluding deposits vs the target path, and drawdown vs your max.
  - Positions table.
- **Proposals inbox:**
  - Pending first with an expiry countdown, verdict and conviction. The detail page shows the full thesis as text, with http(s) links only.
  - Approve / reject (optional reason) sends a command with one idempotency key per click, then polls the command for up to 30 s. Expired proposals show no buttons.
- **API:** `GET /portfolio/history` (Decimal, time-weighted returns with flows, drawdown on the TWR index, rebased benchmark), `POST /goals/feasibility` (fixed seed, rate-limited, 409 without history), `GET /goals/limits`, and new goal fields. The import-linter exception covers only `tradex_risk.feasibility` and `tradex_risk.limits` (D2).
- **Engine and DB:** `publish_state` records `equity_points` (migration 0008; 5-minute throttle, daily closes kept, intraday pruned after 30 days, D4). `pnpm walkforward` stores `strategy_returns`.
- **Client:** `@tradex/api-client` session helpers (`createBrowserClient`, `createServerClient`, `withReauth`); regenerated schema.

## Results
- `pnpm check` green:
  - Python: **919 tests**, coverage **99.67%**, per-path gates OK; mypy clean (245 files); import-linter **16 contracts** kept.
  - TS: web **115 tests** (100% lines, 95% branches), api-client **20 tests** (100% lines, 97% branches).
- Integration: 7/7 against local Postgres + Redis (migration 0008 matches the models).
- Property tests:
  - Equity store, for any schedule: never two points under 5 minutes apart on the same day, and every day that had a call keeps a point.
  - History, for any equity series and flows: drawdown ∈ [0, 1] and 0 at each new peak.
  - Example tests: a deposit isn't a gain and a withdrawal isn't a drawdown; pruning keeps each day's close.
- Live check (`next start` + API): the session redirect, the `/api` rewrite (401 on `/auth/me`, 200 on `/health`) and the CSP. **Not done: an end-to-end login.** It needs your TOTP, and I didn't sign in to your account.

## Refactor step
- Goal field bounds are defined once as `Annotated` types, shared by `PUT /goals` and the feasibility input. OpenAPI is unchanged.
- `REAUTH_REQUIRED` is one constant, used by the API dependency, commands, goals and the TS client.
- The async page sections take a `load` prop and are tested directly. The pages are one line each.
- CSP: dropped `'strict-dynamic'` after the live check showed the prerendered shell's scripts carry no nonce.

## Fixes found while running it
- **Blank keys looked like bad keys:** `TRADEX_ALPACA_API_KEY_ID=` (as in `.env.example`) became an empty string, skipped the missing-key check and reached Alpaca as `HTTP 401: unauthorized`. `DataSettings` now treats blank values as not set (`env_ignore_empty`), so you get "set TRADEX_ALPACA_API_KEY_ID and …". Regression test in `test_execution_wiring.py`.
- **Drawdown precision:** the property test found a series (125 → 82 → 125) where the line was back at its peak but drawdown read 1e-28. Drawdown is now measured on the drawn growth line. Regression test added. After both fixes: 922 Python tests, 99.68%.

## For you to do
- Run it end to end (spec 011 test plan):
  1. `pnpm dev:infra && pnpm db:migrate` (0008), then `pnpm dev:api`, `pnpm engine` and `pnpm dev:web`.
  2. Log in at http://localhost:3000 and set goals: tighten, then loosen, which asks for a code.
  3. Check the overview, then approve a paper proposal.
- Optional: `pnpm walkforward --strategy trend_rotation …` so the feasibility check uses strategy returns instead of the SPY proxy. `pnpm backfill` must include SPY for the proxy and the benchmark line.
- If the browser console ever shows a CSP violation after a Next.js upgrade, update `SHELL_SCRIPT` and its hash in `apps/web/src/proxy.ts` together.

## Next
Day 12: bots, analytics, capital, research and audit pages, and live WebSocket updates in the UI.
