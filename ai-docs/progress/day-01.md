# Day 1 — Foundation (2026-12-05)

Spec: [001-foundation](../specs/001-foundation.md) · ADR: [0001](../adr/0001-monorepo-and-stack.md) · Branch: `feat/day-01-foundation`

## Done
- **Monorepo:** uv workspace on Python 3.12 (`apps/api`, `packages/py/core`, `packages/py/db`); pnpm/Turborepo root config (web app comes on Day 11).
- **`tradex-core`:**
  - `Settings`: paper by default; `live` refuses to load without `TRADEX_LIVE_TRADING_CONFIRMED=true`; secrets as `SecretStr`.
  - JSON logging that redacts secrets (URL credentials, `api_key=`, bearer tokens, sensitive field names).
  - `Clock` (system + fixed; UTC only; never goes backwards).
  - **`Money` / `Quantity` (money path):** `Decimal` only, floats rejected, cross-currency math raises, rounding always toward less risk (quantity down, stops toward entry, limits never overpay or undersell). Property-tested.
  - Audit hash chain (tamper detection), property-tested.
- **`tradex-db`:** foundation tables (`instruments`, `bots`, `capital_ledger`, `audit_log`), exact `NUMERIC(28,10)` money columns, safety check constraints, migration `0001` with the TimescaleDB extension and an **append-only trigger on the capital ledger** (UPDATE/DELETE/TRUNCATE blocked).
- **`tradex-api`:** FastAPI app factory, `/health`, `/ready` (DB + Redis, 503 when degraded), security headers, docs disabled in prod.
- **Quality gates:** ruff, mypy strict, import-linter contracts, pytest + hypothesis, 80% coverage gate plus a per-path gate (80% per package, 95% money paths) in `scripts/check_coverage.py`, pre-commit (gitleaks, private-key detection), GitHub Actions CI (quality, integration with Postgres/Redis services, pip-audit, bandit, gitleaks, diff-cover ≥ 80% on PRs).
- **Claude Code hooks** (`.claude/settings.json`): ruff format + fix after every edit; Stop hook runs the full suite + coverage gates and blocks finishing on failure (pipe-tested: passes when green, exits 2 on a failing test, loop guard on the second attempt).
- **SDLC scaffolding:** spec + ADR templates, PR template (money-path and refactor checklist), CHANGELOG, README, CLAUDE.md commands.

## Results
- Unit tests: **all passing**, coverage **99.6%** (`money.py` 100% after the refactor).
- Per-path coverage gates: OK. Lint, types (mypy strict), import contracts: clean.

## Refactor step
- Step validation in `money.py` now reuses the amount validator (mypy found an unreachable branch).
- Removed an unusable custom exception from settings (Pydantic wraps validator errors).
- `main.py` compares the environment enum, not a string.
- Added a schema-drift integration test (migration must match the models exactly).

## Decisions / notes
- Python **3.12** pinned (3.15 is installed but the quant libraries are most reliable on 3.12). See ADR 0001.
- Starlette now requires `httpx2` for its test client; switched the dev dependency.
- Env var names use the `TRADEX_` prefix (e.g. `TRADEX_TRADING_MODE`).
- Domain tables beyond the foundation are added by the feature that owns them (spec per feature).

## Restructure (same day, after review)
Feedback: the repo was disorganized (Python and Node config mixed, no Next.js setup). Fixed:
- Shared `apps/` + `packages/{py,ts}/` layout (user's choice); Python and TypeScript never share a folder.
- **Next.js app scaffolded now** (not Day 11): organized `src/app` (thin routes), `src/components/<feature>`, `src/lib`, tests next to the code. Overview page shows live backend status, verified end to end against the running API.
- `@tradex/config` and `@tradex/api-client` (generated from OpenAPI; CI fails if stale).
- Root scripts run both sides; README per app/package; CI frontend + API-contract jobs; stop hook covers TS.
- Results: Python 124 tests, TS 24 tests, both 100% coverage; lint, types and `next build` clean.
- Note: the Next.js generator picked ESLint 10; some Next lint plugins only declare support up to ESLint 9 (peer warnings). Linting works; revisit if a plugin breaks.

## Open / next
- Day 2: data layer (market-data interface, Alpaca + CCXT adapters, FRED/EDGAR, backfill, data QA, universe).
