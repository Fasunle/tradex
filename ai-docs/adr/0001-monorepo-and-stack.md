# 0001 — Monorepo layout and core stack

Status: accepted · Date: 2026-12-05

## Context
Tradex needs a Python quant/trading engine, a FastAPI backend and a Next.js dashboard, built in two weeks by a small team with strict quality gates (doc 10). The user requires a monorepo.

## Decision
- One repo: a **uv workspace** for Python (`apps/api`, `apps/engine`, `packages/py/*`) and **pnpm + Turborepo** for TypeScript (`apps/web`, `packages/ts/*`).
- **Python 3.12** (pinned in `.python-version`), even though newer versions are installed locally: the quant ecosystem (pandas, numpy, vectorbt, TA libraries) is most reliable on 3.12.
- **FastAPI** for the API, **PostgreSQL 16 + TimescaleDB** and **Redis 7** via Docker Compose, SQLAlchemy 2 + Alembic.
- Packages are created on the day they're first needed, not as empty shells, so every package always meets the coverage gate.
- Dependency direction (enforced by import-linter): `core` ← everything else; `risk` and `capital` depend only on `core`; `research` never imports `execution`.

## Consequences
- One lockfile per language, one CI pipeline, shared tooling config at the root.
- Adding a package = a new folder under `packages/py/` added to the workspace and the import-linter contracts.
- The web app is scaffolded on Day 11. Until then, only the pnpm/Turborepo root config exists.
