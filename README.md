# Tradex

AI research & trading bot for personal use: a quant engine plus a Claude research analyst, with a deterministic risk engine that has the final say. **Paper trading first.** Real money only after the promotion gates pass.

Design docs: [`ai-docs/`](ai-docs/README.md). Project rules: [`CLAUDE.md`](CLAUDE.md).

## Requirements
- [uv](https://docs.astral.sh/uv/) (installs Python 3.12 for you)
- Docker (Postgres + TimescaleDB, Redis)
- Node 20+ and pnpm (only for the web app, from Day 11)

## Quick start
```bash
cp .env.example .env                                    # never commit .env
uv sync                                                 # install the Python workspace
docker compose -f infra/docker-compose.dev.yml up -d --wait
uv run alembic -c packages/py/db/alembic.ini upgrade head
uv run uvicorn tradex_api.main:create_app --factory --reload --host 127.0.0.1 --port 8000
# open http://127.0.0.1:8000/health and /ready
```

## Checks (all must pass before a PR)
```bash
uv run ruff format --check . && uv run ruff check .     # format + lint
uv run mypy packages/py apps/api scripts                # types (strict)
uv run lint-imports                                     # package dependency rules
uv run pytest --cov --cov-report=json                   # tests, >= 80% coverage
uv run python scripts/check_coverage.py                 # 80% per package, 95% money paths
uv run pytest -m integration                            # needs the docker services
uv run pre-commit install                               # once: run checks on every commit
```

## Layout
```
apps/api/            FastAPI service
packages/py/core/    settings, logging (secret redaction), clock, Money types, audit hashing
packages/py/db/      SQLAlchemy models, Alembic migrations
infra/               docker compose
scripts/             coverage gate, Claude Code hooks
ai-docs/             design docs, specs, ADRs, progress notes
```
Other packages (data, quant, research, risk, capital, execution, backtest) and the web app are added on the day they're built. See [ai-docs/06](ai-docs/06-implementation-plan.md).

> Not financial advice. Personal tool only.
