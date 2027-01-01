# @tradex/web

The Tradex dashboard: Next.js (App Router) + TypeScript + Tailwind. Web first and responsive, so it also works in mobile browsers.

## Run
```bash
cp apps/web/.env.example apps/web/.env.local    # TRADEX_API_URL, server-side only
pnpm dev:web                                   # http://localhost:3000 (start the API too: pnpm dev:api)
```

## How it talks to the API (spec 011)
```
browser ──/api/* (same origin, cookies)──> Next.js rewrite ──> FastAPI (TRADEX_API_URL)
browser <──HTML── server components ──(forward the Cookie header)──> FastAPI
```
- **Same origin:** `next.config.ts` rewrites `/api/:path*` to `TRADEX_API_URL` (Caddy does the same in prod). The `tradex_session` cookie stays first-party, so `SameSite=Strict` works.
- **Session gate:** `src/proxy.ts` sends any page without a session cookie to `/login?next=…` (`next` must be a same-site path). A 401 from the API also redirects to `/login`. The API checks the session on every call either way.
- **CSRF and commands:** the browser client (`createBrowserClient` from `@tradex/api-client`) adds `X-CSRF-Token` from the `tradex_csrf` cookie. Commands go through `withReauth`: one `Idempotency-Key` per click; on "re-authentication required" the re-auth dialog asks for a TOTP code and retries with the same key. Then `waitForCommand` polls `GET /commands/{id}` (1 s, up to 30 s).
- **CSP:** set per request in `src/proxy.ts`: `script-src 'self'`, a fresh nonce, and the SHA-256 of the prerendered shell's one inline script (pinned in `proxy.test.ts`). No `'unsafe-inline'` scripts, no eval in prod. If a Next upgrade changes that inline script, the page logs a CSP violation: update `SHELL_SCRIPT` and the hash together.
- **Money display:** amounts stay Decimal strings from the API, formatted with BigInt (`lib/format.ts`). Floats appear only at the chart boundary (ADR 0002).

## Pages
| Route | What |
|---|---|
| `/login` | Username, password, 6-digit code |
| `/` | Overview: equity/cash/capital/exposure/P&L cards, stale and halted banners, equity vs benchmark + drawdown chart (1W–All), goal progress, positions, system status |
| `/proposals`, `/proposals/[id]` | Proposals inbox (pending first, expiry countdown) and the full research thesis; approve / reject with an optional reason |
| `/settings/goals` | Goal & risk wizard: capital → target → risk level (limits shown) → review with the feasibility estimate |
| `/bots`, `/bots/[id]`, `/bots/new` | Bot cards (status, health dot, allocation used, P&L, pause/resume/flatten); detail with Run now and Test trade (spec 016), positions (stop distance, time in trade, research), orders, fills, decisions, its numbers, settings and a live feed; create/edit (raises ask for a code); loss limits with today's loss and the loss from the peak; a bot halted by its maximum loss resumes with a reason; a danger zone to delete a stopped, empty bot (type its name; disabled with the reason otherwise) |
| `/journal` | Won and lost trades with why, buys that never happened, winners against losers, CSV export; filtered by `?result=&bot=` |
| `/analytics` | Bot scores and strategy ratings (best first, advice only); Limits (drawdown, daily-loss breaker), health per bot and market with the suggested action, goal progress; metrics filtered by `?range=&bot=&market=` (GET form, works without JS): returns, trade quality, execution, attribution, monthly heatmap, rolling Sharpe, exposure bars, correlation |
| `/backtests`, `/backtests/[strategy]` | Latest walk-forward per strategy: OOS equity curve, metrics, folds, parameter stability |
| `/crypto`, `/crypto/[BTC-USD]` | Candles 15m/1h/1d with EMA 20, volume, our fills as markers and live stop lines; order book with depth bars; recent trades; polled every 2 s while the tab is visible; our positions as of the engine's state |
| `/capital`, `/research`, `/research/[id]`, `/audit`, `/controls` | Capital & payouts with "Move to trading" (asks for a code) and "Move to vault", CSV exports and simulated transfers (only when the engine runs the simulated broker; on Alpaca paper the page explains how to change the balance on Alpaca instead); research reports and scorecard; audit log with chain verify; re-arm and reconciliation reset. The **Halt** button is in the shell on every page |

Live updates: one WebSocket per tab (`src/lib/live.ts` reducer + `components/live/live-provider.tsx`) to `/api/ws/events`, resumed with `last_id`, reconnecting with backoff and a "reconnecting…" banner whenever it isn't live. Pages refresh their server data on relevant events (`state_published` after each engine publish).

## Structure
```
src/
├─ proxy.ts                session gate + per-request CSP
├─ app/                    routes only: thin pages that compose components
│  ├─ layout.tsx, page.tsx, login/, proposals/, settings/goals/
│  └─ globals.css          Tailwind 4 + shadcn theme variables (dark)
├─ components/
│  ├─ ui/                  shadcn/ui primitives (generated: `pnpm dlx shadcn add <name>`)
│  ├─ layout/              app shell, sidebar, sign-out
│  ├─ auth/                login form, re-auth dialog provider
│  ├─ portfolio/           cards, positions, equity chart (Lightweight Charts), goal progress
│  ├─ proposals/           list, thesis (text only, http(s) links), approve/reject
│  ├─ goals/               wizard
│  └─ status/              system status card
├─ lib/                    non-UI code: server loaders (server-api.ts), commands, formatting, chart data, env, navigation
└─ test/                   setup, fake API client, fixtures
```
Rules:
- **Pages stay thin.** Data loading lives in `lib/`, UI in `components/<feature>/`. Async server sections take a `load` prop so tests can call them directly.
- **Tests sit next to the code** (`*.test.ts(x)`), Vitest + Testing Library, **≥ 80% coverage** enforced (`components/ui/**` excluded: generated).
- **Backend calls go through `@tradex/api-client`** (generated, typed). No hand-written `fetch` to the API.
- The API URL is read server-side (`TRADEX_API_URL`); nothing secret reaches the browser. Research text is rendered as text, never HTML.

## Scripts
`dev` · `build` · `lint` · `typecheck` · `test` · `test:coverage`, or from the root via Turborepo (`pnpm test:ts`, `pnpm lint:ts`, ...).
