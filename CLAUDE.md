# Tradex — Project Rules

AI research & trading bot (personal use). Design docs live in `ai-docs/` (start with `ai-docs/README.md`). All plans, specs, ADRs and progress notes go in `ai-docs/`.

## Non-negotiable rules
- **Test coverage ≥ 80% (line and branch) for every package, always.** ≥ 95% for `risk`, `execution`, `capital`. New/changed lines in a PR ≥ 80% (diff-cover). Never lower thresholds or add `# pragma: no cover` without a written reason.
- **All tests must always pass.** Never finish a task, commit, or open a PR with a failing test. No skipping, `xfail`, or deleting tests to get green. Flaky tests get fixed, not retried.
- **Follow the SDLC workflow in `ai-docs/10-development-workflow.md`:** explore → spec/plan → (approval for money/risk/security/scope changes) → test first → implement → **refactor** → verify → review → document → PR.
- **Refactor step is mandatory** at the end of every implementation and every bug fix (red → green → refactor), with all tests green after each refactor. Bug fixes start with a failing regression test.
- **Money paths need extra care** (ai-docs/10 §2a): risk, execution, capital, broker adapters, OMS, reconciliation, sizing, sweeps, ledger, fees, P&L. Spec + user approval required; ≥ 95% coverage + ≥ 85% mutation score; property tests for the invariants; `Decimal`/`Money` types only, never floats; round toward less risk; idempotent orders; fail closed; behind a feature flag; the user reviews every money-path PR.
- **Docs change with the code**, in the same PR: specs (`ai-docs/specs/`), ADRs (`ai-docs/adr/`), package READMEs, `CHANGELOG.md`, docstrings.
- **Security (ai-docs/08-security.md):** never commit secrets; never log keys; broker/exchange keys never get withdrawal permission; the LLM never gets order tools or keys.
- **Money safety:** the risk engine's hard caps live in code and must not be bypassed. Exposure can never exceed trading capital (ai-docs/09).
- **Same code in backtest, paper and live.** Only adapters change.
- Never merge PRs or push to `main`. Never switch anything to live trading without explicit user approval.

## Stack
Python 3.12 (uv workspace): FastAPI, SQLAlchemy/Alembic, Postgres+TimescaleDB, Redis, APScheduler, Anthropic SDK. Web: Next.js + TypeScript + Tailwind + shadcn/ui, TradingView Lightweight Charts, ECharts. Monorepo with pnpm/Turborepo. See ai-docs/03.

## Commands
- Install: `uv sync` · Infra: `docker compose -f infra/docker-compose.dev.yml up -d --wait` · Migrate: `uv run alembic -c packages/py/db/alembic.ini upgrade head`
- Run API: `uv run uvicorn tradex_api.main:create_app --factory --reload --host 127.0.0.1 --port 8000`
- Tests + coverage: `uv run pytest --cov --cov-report=json && uv run python scripts/check_coverage.py`
- Integration tests (needs docker): `uv run pytest -m integration`
- Lint/format: `uv run ruff format . && uv run ruff check .` · Types: `uv run mypy packages/py apps/api scripts` · Imports: `uv run lint-imports`
- New package: add under `packages/py/<name>/` (src layout, `tradex_<name>`), register in root `pyproject.toml` (workspace members, sources, coverage source, import-linter) and money globs if it handles money.
- Hooks (`.claude/settings.json`): ruff runs after each edit; the full suite + coverage gates run before a task can finish.

## Conventions
- Conventional Commits; branches `feat/…`, `fix/…`, `chore/…`.
- Types everywhere (mypy strict on risk/execution/capital; `tsc` strict). Google-style docstrings on public APIs. Comments explain *why*.
- Unit tests: no live network, fixed seeds, frozen time. Brokers/Claude mocked or recorded.
