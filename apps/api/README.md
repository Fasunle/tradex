# tradex-api

The Tradex HTTP API: FastAPI + Pydantic v2, served by Uvicorn. The web dashboard talks to it through the generated client in `packages/ts/api-client`.

## Run
```bash
pnpm dev:infra && pnpm db:migrate    # Postgres + Redis, schema
pnpm dev:api                         # http://127.0.0.1:8000  (docs at /docs outside prod)
```

## Structure
```
src/tradex_api/
├─ main.py             app factory: settings, logging, security headers, routers
├─ health.py           /health (liveness), /ready (DB + Redis readiness, 503 when degraded)
└─ openapi_export.py   writes openapi.json for the TS client (pnpm generate:api-client)
tests/                 TestClient tests, readiness checks injected (no real services)
```
Rules: one router module per feature (added from Day 10: goals, portfolio, bots, proposals, analytics, capital, controls). Dependencies (DB, Redis, clock) are injected so tests never need real services. After any change to endpoints or response models, run `pnpm generate:api-client`.
