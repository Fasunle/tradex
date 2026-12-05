# Tradex

AI research & trading bot for personal use: a quant engine plus a Claude research analyst, with a deterministic risk engine that has the final say. **Paper trading first.** Real money only after the promotion gates pass.

Design docs: [`ai-docs/`](ai-docs/README.md). Project rules: [`CLAUDE.md`](CLAUDE.md).

## Requirements
- [uv](https://docs.astral.sh/uv/) (installs Python 3.12 for you)
- Docker (Postgres + TimescaleDB, Redis)
- Node 20+ with corepack (`corepack enable` gives you the pinned pnpm)

## Quick start
```bash
cp .env.example .env                    # backend config, never commit .env
cp apps/web/.env.example apps/web/.env.local
pnpm setup                              # uv sync + pnpm install
pnpm dev:infra                          # Postgres + TimescaleDB, Redis (docker)
pnpm db:migrate
pnpm backfill                           # price history for the universe (see apps/engine)
pnpm dev:api                            # http://127.0.0.1:8000
pnpm dev:web                            # http://localhost:3000
pnpm engine --benchmark SPY             # paper trading loop on its schedule (needs Alpaca paper keys)
```

## Checks (all must pass before a PR)
| Command | Backend (Python) | Frontend (TypeScript) |
|---|---|---|
| `pnpm lint` | ruff format + lint, import-linter | ESLint (Next.js rules) |
| `pnpm typecheck` | mypy strict | `tsc --noEmit` (strict) |
| `pnpm test` | pytest, ≥ 80% coverage, 95% money paths | Vitest, ≥ 80% coverage |
| `pnpm test:integration` | migrations + DB against docker services | |
| `pnpm build` | | `next build` |
| `pnpm check` | everything above except integration | |

Each side also runs on its own (`pnpm test:py`, `pnpm test:ts`, ...). After changing API endpoints, run `pnpm generate:api-client`; CI fails if the generated client is stale. Run `uv run pre-commit install` once to check every commit.

## Repository layout
```
tradex/
├─ apps/                         deployable applications
│  ├─ api/                       FastAPI service (Python)              → apps/api/README.md
│  ├─ engine/                    jobs + CLI: backfill, research, paper engine → apps/engine/README.md
│  └─ web/                       Next.js dashboard (TypeScript)        → apps/web/README.md
├─ packages/                     shared libraries, split by language
│  ├─ py/                        Python packages (uv workspace members)
│  │  ├─ core/                   settings, logging, clock, Money, market types, audit → README
│  │  ├─ data/                   market data (Alpaca, CCXT), FRED, EDGAR, QA, ingest → README
│  │  ├─ db/                     models, migrations, bar store          → README
│  │  ├─ quant/                  indicators, factors, regime, strategies → README
│  │  ├─ backtest/               event-driven simulator, costs, metrics  → README
│  │  ├─ risk/                   risk engine, breakers, risk gate, bots   → README
│  │  ├─ capital/                ledger, trading capital, vault, sweeps   → README
│  │  ├─ research/               Claude research agent, nightly pipeline  → README
│  │  ├─ execution/              orders, OMS, brokers, reconciliation     → README
│  │  └─ orchestrator/           signals + research → risk gate → approvals/OMS → README
│  └─ ts/                        TypeScript packages (pnpm workspace members)
│     ├─ api-client/             typed client generated from the API's OpenAPI schema
│     └─ config/                 shared tsconfig + Vitest coverage rules
├─ infra/                        docker compose (dev); prod files on Day 14
├─ scripts/                      repo tooling: coverage gate, Claude Code hooks
├─ ai-docs/                      design docs, specs, ADRs, progress notes
├─ pyproject.toml · uv.lock      Python workspace root (all Python tool config lives here)
└─ package.json · pnpm-workspace.yaml · turbo.json · pnpm-lock.yaml   TypeScript workspace root
```
Python code only lives under `apps/api`, `apps/engine`, `packages/py` and `scripts`. TypeScript code only lives under `apps/web` and `packages/ts`. Each app and package has a README.

> Not financial advice. Personal tool only.
