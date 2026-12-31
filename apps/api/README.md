# tradex-api

The Tradex HTTP API: FastAPI + Pydantic v2, served by Uvicorn. The web dashboard talks to it through the generated client in `packages/ts/api-client`. Design: [spec 010](../../ai-docs/specs/010-api.md).

**The API never trades.** It has no broker keys and no order code (an import-linter contract keeps it on `tradex_core` + `tradex_db`, plus the pure maths modules `tradex_risk.feasibility` and `tradex_risk.limits` for the goal wizard, spec 011 D2). State-changing requests become audited rows in `engine_commands`. The engine picks them up every 2 s and runs them through the risk gate, OMS and capital book. Live state comes from the engine's snapshots. Events come from the Redis stream `tradex:events`.

## Run
```bash
pnpm dev:infra && pnpm db:migrate    # Postgres + Redis, schema (migration 0007 adds users/sessions/commands)
pnpm api:generate-keys               # prints TRADEX_TOTP_KEY and TRADEX_SESSION_SECRET: put them in .env
pnpm api:create-user --username me   # asks for a password (12+ chars), prints the TOTP URI once
pnpm dev:api                         # http://127.0.0.1:8000  (docs at /docs outside prod)
pnpm engine                          # runs the commands and publishes state/events
```
Settings (`.env`): `TRADEX_API_ORIGIN` (dashboard origin for CORS and the WebSocket check), `TRADEX_SESSION_SECRET`, `TRADEX_TOTP_KEY` (secrets, environment only), `TRADEX_COOKIE_SECURE` (defaults to true in prod), `TRADEX_BENCHMARK` (default `SPY`), `TRADEX_TRUSTED_PROXIES` (default `127.0.0.1`: only these may set `X-Forwarded-For`, so the per-IP rate limit sees the real client behind the Next.js rewrite or Caddy; `pnpm dev:api` passes `--no-proxy-headers` so uvicorn doesn't apply it twice). Without the two secrets, every login fails closed (503).

## Auth (doc 08 §2.3)
- One user, password (argon2id) + 6-digit TOTP. No sign-up endpoint. Re-running `create-user` replaces the user and signs every session out.
- `POST /auth/login` sets `tradex_session` (HttpOnly, SameSite=Strict, Secure in prod, opaque random token, only its SHA-256 stored) and `tradex_csrf`. Sessions expire after 30 min idle or 12 h total. `POST /auth/logout`, `GET /auth/me`, `POST /auth/reauth`.
- 5 failures within 15 min lock the account for 15 min (stored in the DB, so it survives restarts). Failed re-auths count too. Per-IP rate limit on `/auth/*`. A TOTP step is accepted once. Every login, failure, lockout and logout is audited.
- **CSRF:** every state-changing request sends `X-CSRF-Token` equal to the `tradex_csrf` cookie. The token is an HMAC of the session, so it can't be forged.
- **Re-authentication:** sensitive commands need `X-Reauth-TOTP: <fresh code>` or a login/re-auth within the last 5 min. Sensitive = re-arm, reconciliation reset, cap raise, vault unlock, loosening goals, and (checked by the engine against current values) raising autonomy or an allocation. Pause, flatten, delete, reject, halt and lock never need it.

## Endpoints
| | |
|---|---|
| Reads (session) | `GET /portfolio` `/positions` `/orders` `/fills` `/bots` `/bots/{id}` `/proposals?status=` `/research/reports` `/research/reports/{id}` `/research/scorecard` `/capital` `/capital/ledger` `/capital/transfers` `/analytics/bots` `/audit` `/audit/verify` `/goals` `/commands` `/commands/{id}` |
| Commands (session + CSRF + `Idempotency-Key`, `202` with the command) | `POST /proposals/{id}/approve\|reject`, `POST /bots`, `PATCH /bots/{id}` (one of params / autonomy / allocation / limits; loosening a loss limit needs re-auth), `POST /bots/{id}/pause\|resume\|flatten\|run\|test-trade` (spec 016: the results are `last_check` and `test_trade` on `/bots/{id}`), `DELETE /bots/{id}` (spec 013: archived bots are hidden and 404), `POST /controls/halt\|rearm`, `POST /controls/reconciliation/reset`, `POST /capital/cap-raise\|vault-unlock\|lock`, `POST /capital/simulated-deposit\|simulated-withdrawal` (paper only) |
| Goals | `PUT /goals` (tightening is free, loosening needs re-auth; an unrealistic target needs `acknowledge_unrealistic`; the audit row records the feasibility result; applies on the next engine start). `GET /goals/limits?max_drawdown=` (each risk level's limits). `POST /goals/feasibility` (Monte Carlo, fixed seed, rate-limited; resamples the `strategy_returns` snapshot from `pnpm walkforward`, else the benchmark, labelled as a proxy; `409` without enough history) |
| History | `GET /portfolio/history?range=1w\|1m\|3m\|1y\|all` (equity, benchmark rebased, drawdown, time-weighted return excluding deposits, goal progress; Decimal strings) |
| Journal (spec 019) | `GET /journal?bot=&result=won\|lost\|even` (closed trades and missed buys with reason and market conditions), `GET /journal/export.csv` (one labelled row each, for training) |
| Analytics (spec 012) | `GET /analytics?bot=&market=&range=1m\|3m\|1y\|all` (trade quality, slippage vs limit, fees, returns from daily marks, attribution by bot/strategy/symbol/market, monthly returns, rolling 30-day Sharpe, exposure by market, bot correlation; ratios to 6 places). `GET /analytics/health`: 🟢🟡🔴⚪ per bot and market against the strategy's walk-forward (suggestions only), drawdown and today's P&L against your limits. `GET /analytics/scores` (spec 017): bots and strategies scored 0 to 100 on profit for the risk taken, with advice on each bot's funds (`scoring.py`, `score_report.py`) |
| Backtests (spec 012) | `GET /backtests`, `GET /backtests/{strategy}`: the latest `pnpm walkforward` per strategy (OOS equity, metrics, folds, parameter stability); `404` until one ran |
| Market data (spec 012) | `GET /market/crypto` (tracked crypto symbols), `GET /market/crypto/{BTC-USD}/candles?tf=15m\|1h\|1d`, `/book` (top 20 each side), `/trades` (latest 50). Intraday, book and trades come from Alpaca's **public** API with **no keys** (2 s cache, 1 MB cap, 180 requests/min per session, `503` "market data unavailable" on any upstream trouble); daily candles from our stored bars. Shown only, never traded on |
| Exports (spec 012) | `GET /capital/export.csv?kind=transfers\|ledger\|realized` (formula-injection safe; not tax advice). `GET /capital/ledger?entry_type=&bucket=`, `GET /bots/strategies`, `GET /proposals?bot_id=` |
| Stream | `WS /ws/events`: dashboard origin + session cookie. First a `snapshot` (portfolio, bots, pending proposals), then `event` messages (`id`, `kind`, `bot_id`, `payload`) and `ping`s. Reconnect with `?last_id=`: resumes if that id is still in the stream, else `resync` with a fresh snapshot. |

Commands: a replayed `Idempotency-Key` returns the first command (`replayed: true`). The same key on a different command is `409`. A command the engine hasn't picked up within 5 min expires and never runs. The outcome comes as a `command_done` / `command_failed` event and on `GET /commands/{id}`.

`/portfolio` is `503` until the engine has published its first state. `stale: true` means no update for 3 min (is the engine running?). P&L total = realized (ledger) + unrealized; deposits are excluded.

## Structure
```
src/tradex_api/
├─ main.py             app factory: context, CORS, security headers, routers
├─ settings.py         API settings (origin, secrets, cookie flag) and session/lockout constants
├─ context.py          ApiContext (db, clock, auth, stores, events, rate limiter)
├─ auth/               crypto (argon2id, TOTP, Fernet, tokens), service (login/lockout/sessions/re-auth), deps
├─ commands.py         audited, idempotent insert into engine_commands (the Submit dependency)
├─ feasibility.py      goal feasibility: picks the returns source, runs tradex_risk.feasibility
├─ history.py          equity history: time-weighted returns, drawdown, benchmark, goal progress
├─ queries.py          read models (snapshots, orders, fills, ledger, analytics from fills in Decimal)
├─ schemas.py          response models (money as Decimal strings)
├─ events.py           EventSource protocol + Redis XREAD implementation
├─ routers/            auth, portfolio, bots, proposals, research, capital, controls, audit, goals, commands, ws
├─ cli.py              create-user, generate-keys
├─ testing.py          test rig (SQLite, fixed clock, fake stream, real TOTP sign-in)
├─ health.py           /health, /ready
└─ openapi_export.py   writes openapi.json for the TS client (pnpm generate:api-client)
```
Tests use TestClient on in-memory SQLite with a fixed clock and a fake event stream. `test_events_integration.py` needs Redis (`pnpm test:integration`). After any change to endpoints or response models, run `pnpm generate:api-client`.
