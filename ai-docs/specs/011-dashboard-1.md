# 011 — Dashboard I: login, goals wizard, portfolio overview, proposals inbox

Status: implemented 2026-12-06 (D1–D5 as recommended; see Implementation notes) · Owner: Claude · Date: 2026-12-06 · **Money path: yes** (read-only P&L/equity history; approve/reject proposals; goal changes feed the risk profile) · **Security: yes** (login, session, CSRF in the browser)

## Goal
Day 11 of doc 06. The first real dashboard pages on top of the Day 10 API:
1. **Login** (password + TOTP), sign-out, and re-authentication prompts for sensitive actions.
2. **shadcn/ui** set up as the component base.
3. **Goal & risk wizard** (doc 04 §1) with a **feasibility check** before saving.
4. **Portfolio overview**: equity vs benchmark, drawdown, positions, goal progress.
5. **Proposals inbox**: pending first, approve/reject, full research thesis.

The dashboard never computes money. It shows what the API returns (Decimal strings) and sends commands. The engine still does everything through the risk gate.

## Decisions for you (recommendation first)
| # | Decision | Recommendation | Alternative |
|---|---|---|---|
| D1 | **How the browser reaches the API** | **Same origin.** The browser calls `/api/*` on the dashboard. Next.js rewrites that to FastAPI in dev; in prod (Day 14) Caddy routes `/api` the same way. The session cookie stays first-party and `SameSite=Strict` works. Server components forward the incoming cookie for page loads | Browser calls `:8000` directly with CORS. Breaks in dev: `localhost:3000` and `127.0.0.1:8000` are different sites, so `SameSite=Strict` cookies never get sent |
| D2 | **Where the feasibility check runs** | **In the API.** Allow `tradex_api` to import just `tradex_risk.feasibility` and `tradex_risk.limits`: pure maths and constants with no state, gate or orders. The import-linter contract names those two modules, and everything else in `tradex_risk` stays forbidden | An engine command: the wizard would wait 2+ s and poll for every slider change |
| D3 | **What the Monte Carlo resamples** | `pnpm walkforward` stores its stitched out-of-sample daily returns as a snapshot (`strategy_returns`, like the scorecard). The wizard uses them. Without them it falls back to the benchmark (SPY from `bars`), clearly labelled "proxy: benchmark history, run `pnpm walkforward`" | Benchmark only. Honest, but it says nothing about our strategies |
| D4 | **Equity history** (needed for the chart, drawdown and goal progress) | New table `equity_points` (migration 0008). The engine's `publish_state` (every minute) writes at most one point per 5 minutes. A daily close point is kept forever; intraday points are pruned after 30 days | Rebuild equity from fills + bars on every request: slow and duplicates engine logic |
| D5 | **Goal fields** | Store only what something uses: risk level and max drawdown (already used by the engine), plus target annual return, horizon, starting capital and monthly contribution (used by feasibility and goal progress). These stay in the existing JSON `goals.payload`, so no migration. Markets, exclusions and autonomy are **not** in the wizard yet: the engine doesn't read them, and storing them would pretend they're enforced. Autonomy stays per bot (Day 12) | All doc 04 fields now, some ignored |

## Acceptance criteria
### Auth in the browser
- [x] `/login` page: username, password, 6-digit code. On success it goes to the page you came from, but only same-site paths are allowed (no open redirect). Errors are shown without saying which field was wrong. "Locked" shows when it unlocks. 429 shows "slow down".
- [x] Every other page needs a session. A Next.js `proxy` (middleware) redirects to `/login` when the session cookie is missing; a 401 from the API also redirects. Sign-out button in the shell.
- [x] The API client wrapper sends `credentials: "same-origin"`, `X-CSRF-Token` from the `tradex_csrf` cookie on POST/PUT/PATCH/DELETE, and a fresh `Idempotency-Key` (UUID) per command, created once per user action so a retry reuses it.
- [x] **Re-auth dialog:** when the API answers 403 "needs re-authentication", the page asks for a fresh code and retries the same request once with `X-Reauth-TOTP` and the **same** idempotency key.
- [x] API: the per-IP rate limit uses the real client IP behind the proxy. Uvicorn trusts `X-Forwarded-For` only from the configured proxy (`--forwarded-allow-ips 127.0.0.1`); a test shows a spoofed header from elsewhere is ignored.

### shadcn/ui
- [x] shadcn/ui initialised for Tailwind 4 (button, input, card, dialog, table, badge, tabs, slider, form-field, toast). The dark theme stays. Components live in `src/components/ui/`, with smoke tests for the few that have logic.

### Goal & risk wizard (`/settings/goals`)
- [x] Steps: (1) starting capital, monthly contribution; (2) target annual return, horizon; (3) max drawdown, risk level, with the risk level's limits shown from `tradex_risk.limits` (risk per trade, max position, daily loss, kill switch); (4) review with feasibility.
- [x] `POST /goals/feasibility` (session, no CSRF needed: it doesn't change anything; rate-limited): returns probability of hitting the target, median return, median and 95th-percentile drawdown, probability of a drawdown breach, realistic yes/no, suggestions, and the **data source** (`strategy_returns` with its date range, or `benchmark_proxy`). Fixed seed, so the same input gives the same answer.
- [x] Save calls `PUT /goals` with the new fields. Tightening saves straight away. Loosening opens the re-auth dialog. The page says goals apply on the next engine restart.
- [x] An unrealistic goal can still be saved, but only after ticking "I understand the estimate". The audit row records the feasibility result next to the goal.

### Portfolio overview (`/`)
- [x] Cards: equity, cash, trading capital, exposure (% of trading capital), P&L today and total (from `/portfolio`). A "stale" banner when the engine snapshot is older than 3 minutes. A "waiting for the engine" state on 503.
- [x] `GET /portfolio/history?range=1w|1m|3m|1y|all`: equity points, benchmark rebased to the first equity point, drawdown from peak (Decimal strings computed in Python). Chart: equity vs benchmark (line) + drawdown (area), Lightweight Charts.
- [x] Positions table (symbol, bot, quantity, average price, last price, unrealized P&L, stop) from `/positions`.
- [x] Goal progress: actual return so far, excluding deposits, vs the path to the target (`starting capital × (1 + target)^t` + contributions), and the current drawdown vs your max drawdown, from the API (no maths in the browser).
- [x] The system status card stays.

### Proposals inbox (`/proposals`)
- [x] Pending first, then recent decisions. Each row: symbol, bot, side/quantity, entry, stop, risk gate detail, expiry countdown, research verdict and conviction.
- [x] Detail view: the **full thesis** (bull case, bear case, risks, sources as links) from `/research/reports/{id}`. The proposal links to its report by id; the API adds `report_id` to the proposal summary.
- [x] Approve / Reject buttons send the commands (idempotent). Reject asks for an optional reason. The button shows queued → done/failed by polling `GET /commands/{id}` every second for up to 30 s. Expired proposals can't be approved (button disabled, and the API/engine refuse anyway).

## Design
```
browser ──/api/* (same origin, cookies)──> Next.js rewrite ──> FastAPI :8000
browser <──HTML── Next server components ──(forwards Cookie)──> FastAPI   (page loads)
```
- `packages/ts/api-client`: `createBrowserClient()` (same-origin base `/api`, credentials, CSRF + idempotency middleware via openapi-fetch's middleware hook), `createServerClient(cookieHeader)`, typed `ApiError` (401/403-reauth/409/429/503), `withReauth(request)` helper. Unit tests with a mocked fetch.
- `apps/web`:
  - `src/proxy.ts`: session gate.
  - Pages: `app/login`, `app/page.tsx` (overview), `app/proposals`, `app/proposals/[id]`, `app/settings/goals`.
  - Components: `components/auth`, `components/portfolio`, `components/proposals`, `components/goals`, `components/ui` (shadcn).
  - Data: `lib/server-api.ts` (server-side loaders).
  - `next.config.ts` rewrites `/api/:path*` → `TRADEX_API_URL`.
  - Navigation enables Proposals and Settings.
- API:
  - `POST /goals/feasibility`.
  - `GET /portfolio/history`.
  - New fields on `GoalsIn`.
  - `report_id` on the proposal research summary.
  - Proxy-aware client IP.
  - Import-linter exception (D2).
- Engine: `publish_state` writes `equity_points` (D4). `walkforward` stores the `strategy_returns` snapshot (D3).
- DB: migration 0008 `equity_points` (time PK, equity, cash, trading capital, net deposits, all `NUMERIC(28,10)`).
- Charts: `lightweight-charts`. Numbers are converted to floats **only** at the chart boundary for drawing (ADR 0002); tables and cards show the Decimal strings as sent.

## Money impact
| What can go wrong | Worst case | Prevention |
|---|---|---|
| Wrong P&L / drawdown shown | You make a bad decision from a wrong chart | Computed in Python with Decimal from the engine's own numbers; property test: drawdown ∈ [0, 1] and is 0 at every new peak; returns exclude deposits (test with a deposit mid-series) |
| Double click on Approve | Two commands | One idempotency key per click; the API returns the first command; the button disables while pending |
| Retry after re-auth runs twice | Duplicate command | The retry reuses the same idempotency key (test) |
| Feasibility looks rosier than reality | You choose a risky goal | The source is always shown; the proxy is labelled; the risk level's hard caps still apply in the engine whatever the goal says |
| Loosening goals without re-auth | Bigger losses | The API enforces it (Day 10); the UI only prompts |
| Stale page approves an expired proposal | Stale trade | The engine refuses expired proposals and checks the price band (Day 9); the UI disables the button too |

## Risks & security
- CSRF: the double-submit token is required by the API; the browser adds it automatically. Same-origin plus `SameSite=Strict` means other sites can't ride the session.
- Open redirect on login: `next` is accepted only as a relative path starting with `/` (not `//`), tested.
- No secrets in the browser: the API URL stays server-side (rewrite target), and the TOTP code is never stored.
- `X-Forwarded-For` spoofing: trusted only from the proxy IP (D1).
- XSS: thesis text and sources come from Claude and the web, so they're rendered as text, never HTML. Links are `http(s)` only, `rel="noopener noreferrer"`.
- CSP set per request in `src/proxy.ts` (script-src 'self' + nonce + one pinned hash, no eval in prod); see Implementation notes.

## Test plan
- **TS unit** (Vitest + Testing Library):
  - api-client middleware: CSRF header, idempotency key reuse on retry, re-auth retry once, 401 handling.
  - Login form states (invalid, locked, rate-limited, redirect sanitising).
  - Wizard steps and validation, plus the feasibility display (realistic/unrealistic, proxy label).
  - Overview cards (stale, 503).
  - Positions table.
  - Proposals list ordering, approve/reject flow with polling, expired proposal disabled.
  - Thesis rendered as text (an `<script>` stays text).
- **Python:**
  - `/goals/feasibility`: deterministic, bounds, source selection, rate limit.
  - `/portfolio/history`: ranges, benchmark rebasing, drawdown property test, deposits excluded.
  - Engine equity point writer: 5-minute throttle, daily keep, prune.
  - Walk-forward snapshot.
  - Proxy IP trust.
  - Import contract test (`tradex_api` may import `tradex_risk.feasibility`/`limits` only).
  - Migration 0008 integration test.
- **Run it:** the API, engine and web app end to end: log in with your TOTP, set goals (tighten, then loosen with re-auth), see the overview, approve a proposal in paper mode.

## Docs to update
Web README (auth flow, structure, `/api` rewrite), api-client README, API README (new endpoints, proxy headers), engine README (equity points, walk-forward snapshot), doc 08 checklist (CSP, forwarded headers), CHANGELOG, progress note `day-11.md`.

## Implementation notes (2026-12-06)
Where the build differs from the text above, and why:
- **CSP lives in `src/proxy.ts`, not `next.config.ts`,** because it needs a fresh nonce per request. Cache Components prerender each page's shell at build time, before any request, so the shell's scripts can't carry the nonce. That rules out `'strict-dynamic'` (it would block them). Instead: `script-src 'self' 'nonce-…' 'sha256-…'`. The chunks load under `'self'`. The shell's single inline script (React's reveal timer) is allowed by its SHA-256, which `proxy.test.ts` pins. Checked against `next start`: every script on `/login`, `/`, `/proposals` and `/settings/goals` is allowed. `style-src` allows inline styles, because Radix and the chart set `style=""`. No `'unsafe-inline'` for scripts.
- **Proxy-aware client IP:** uvicorn's `ProxyHeadersMiddleware` runs inside the app with `TRADEX_TRUSTED_PROXIES` (default `127.0.0.1`). `pnpm dev:api` passes `--no-proxy-headers` so uvicorn doesn't apply it a second time.
- **"Locked" shows that the account is locked for up to 15 minutes, not the exact unlock time:** the API's 423 response doesn't include one.
- **Added `GET /goals/limits?max_drawdown=`,** so wizard step 3 can show each risk level's limits from `tradex_risk.limits`. The browser doesn't duplicate them.
- **Exposure %** on the overview is computed in the browser with BigInt from the API's Decimal strings: exact, with no floats. It's display arithmetic, not a money decision.
- **shadcn components added:** button, input, label, table, badge, tabs, checkbox, skeleton, dialog. Slider, card, toast and form-field weren't needed: the wizard uses validated text inputs (exact decimals), cards are plain markup, and statuses are inline `role="status"` text. `src/components/ui/**` is generated and excluded from coverage (the reason is in `vitest.config.mts`).
- **`equity_points` has no net-deposits column.** Returns exclude deposits by reading `external_transfers` at query time (time-weighted returns), so there's one source of truth for flows. Drawdown is measured on the time-weighted index, so a withdrawal never shows as a drawdown.
- **Benchmark** is rebased to the portfolio's growth index where its data starts, not to the first equity point, because the first point may come before the benchmark history does.
- **The feasibility source label** reads "proxy: SPY history (no strategy results yet; run pnpm walkforward)". The benchmark symbol comes from `TRADEX_BENCHMARK`.
- **Not run end to end with a real login:** that needs your TOTP. Checked live: the session redirect, the `/api` rewrite (401 on `/auth/me`, 200 on `/health`) and the CSP. See the progress note.

## Out of scope
Bots pages, analytics, crypto screen, capital page, research page, audit log page (Day 12); WebSocket live updates in the UI (Day 12, also how WS goes through the proxy); passkeys; markets/exclusions in the wizard; mobile-specific layouts beyond responsive.
