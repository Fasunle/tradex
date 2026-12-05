# 001 — Foundation: monorepo, infrastructure, core types, quality gates

Status: approved (plan approval 2026-12-05) · Owner: Claude · Date: 2026-12-05 · Money path: **yes** (`Money` / `Quantity` types)

## Goal
Day 1 of doc 06. A monorepo that installs, lints, type-checks and tests with one command each, with the quality and security gates from docs 08 and 10 enforced from the first commit. It also provides the core building blocks every later package uses: settings, logging with secret redaction, a clock, exact money types, and the database foundation.

## Acceptance criteria
- [ ] `uv sync` installs the Python workspace on Python 3.12. `pnpm`/Turborepo root config exists (web app comes on Day 11).
- [ ] `docker compose -f infra/docker-compose.dev.yml up -d` starts Postgres 16 + TimescaleDB and Redis 7, bound to localhost only.
- [ ] `packages/py/core`:
  - `Settings` (Pydantic Settings): `TRADING_MODE` defaults to `paper`. `live` refuses to load unless `LIVE_TRADING_CONFIRMED=true`. Secrets are `SecretStr`.
  - Structured JSON logging that **redacts secrets** (API keys, tokens, passwords, `SecretStr`).
  - `Clock` abstraction (system + fixed clock for tests). All times are timezone-aware UTC.
  - `Money` and `Quantity` value types: `Decimal` only, floats rejected, currency mismatch is an error, explicit rounding helpers that round **toward less risk**.
- [ ] `packages/py/db`: SQLAlchemy 2 base and session factory, first Alembic migration with the foundation tables (`instruments`, `bots`, `audit_log`, `capital_ledger`). Money columns are `NUMERIC`, never float. Migrations run up and down cleanly against the dev database.
- [ ] `apps/api`: FastAPI app with `/health` (liveness) and `/ready` (DB + Redis check), security headers middleware.
- [ ] Quality gates: ruff, mypy (strict on `core`), pytest with **≥ 80% coverage (95% for money modules)**, import-linter contracts, pre-commit (ruff, gitleaks, basic hygiene), GitHub Actions CI running all of it plus pip-audit and bandit.
- [ ] Claude Code hooks: lint/format after edits; the full test suite + coverage must pass before a task can be finished.
- [ ] SDLC scaffolding: spec/ADR templates, PR template, `CHANGELOG.md`, `.env.example`, root `README.md`, CLAUDE.md commands filled in.
- [ ] All tests pass.

## Design
- Layout per doc 03 §4 and ADR 0001.
- `Money(amount: Decimal, currency: str)`: immutable (frozen dataclass), ISO-4217-style or crypto ticker currency codes (uppercase, 3–10 chars). `+`/`-` only with the same currency. Multiply/divide by `Decimal`/`int` only. Rounding helpers `round_down_to_step` / `round_up_to_step` plus `round_toward_less_risk(side, kind)` for quantity (always down) and stop price (always toward entry).
- `capital_ledger` is append-only (no UPDATE/DELETE at the DB level: enforced by a trigger in the migration), double-entry-ready (`entry_group_id`, signed `amount`, `currency`).
- `audit_log` rows carry `prev_hash` + `hash` (SHA-256 chain). Hash computation lives in `core` and is tested. Wiring it into writes comes on Day 10.

## Money impact
`Money`/`Quantity` sit under every future money calculation. Risks: float contamination, silent currency mixing, rounding that increases position size. Prevention: constructor rejects floats; type errors on cross-currency math; rounding helpers proven by property tests.

**Invariants (property tests):**
- `Money` can never be built from a float, and cross-currency arithmetic always raises.
- `a + b - b == a` exactly for same-currency values.
- `round_down_to_step(q, step) <= q`, the result is a multiple of `step`, and `q - result < step`.
- Quantity rounding never increases size. Stop rounding never moves the stop further from entry.

## Risks & security
Secrets only via env/SecretStr. Logs redact secrets. Dev ports bound to 127.0.0.1. `live` mode double-guarded.

## Test plan
Unit + hypothesis for `Money`/rounding/settings/redaction/hash chain. API tests with `httpx`/TestClient (dependencies overridden). Migration test against Postgres when available (marked `integration`, runs in CI with a service container).

## Docs to update
CLAUDE.md commands, README, CHANGELOG, `ai-docs/progress/day-01.md`.

## Out of scope
Market data (Day 2), all other domain tables (added by the feature that owns them), web app (Day 11), auth (Day 10).
