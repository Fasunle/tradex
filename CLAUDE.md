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
Python 3.12 (uv workspace): FastAPI, SQLAlchemy/Alembic, Postgres+TimescaleDB, Redis, APScheduler, Anthropic SDK. Web: Next.js 16 (App Router) + TypeScript + Tailwind 4, Vitest + Testing Library; charts (Lightweight Charts, ECharts) and shadcn/ui added with the dashboard pages. Monorepo: uv workspace (Python) + pnpm/Turborepo (TS). See ai-docs/03.

## Commands (run from the repo root; see README for the full table)
- Setup: `pnpm setup` · Infra: `pnpm dev:infra` · Migrate: `pnpm db:migrate`
- Run: `pnpm dev:api` (FastAPI :8000) · `pnpm dev:web` (Next.js :3000) · `pnpm backfill` (price history) · `pnpm backtest --strategy …` · `pnpm walkforward --strategy …` · `pnpm factors` · `pnpm research SYMBOL` · `pnpm research:nightly` · `pnpm scorecard` · `pnpm broker-check` · `pnpm engine` (paper loop) (options in apps/engine/README.md)
- All checks: `pnpm check` · Per side: `pnpm lint:py|lint:ts`, `pnpm typecheck:py|typecheck:ts`, `pnpm test:py|test:ts` · Integration: `pnpm test:integration`
- After changing API endpoints/models: `pnpm generate:api-client` (never edit `packages/ts/api-client/openapi.json` or `src/schema.ts` by hand)

## Layout rules
- Python lives only in `apps/api`, `apps/engine`, `packages/py/*`, `scripts`. TypeScript lives only in `apps/web`, `packages/ts/*`. Don't mix them.
- New Python package: `packages/py/<name>/` (src layout, `tradex_<name>`), register it in the root `pyproject.toml` (workspace members, sources, coverage source, import-linter; money globs if it handles money) and give it a README.
- New TS package: `packages/ts/<name>/`, `@tradex/<name>`, extend `@tradex/config` tsconfig + Vitest coverage, add a README.
- Web app: thin pages in `src/app`, UI in `src/components/<feature>/`, data/config in `src/lib/`, tests next to the code. Backend calls only through `@tradex/api-client`.
- Hooks (`.claude/settings.json`): ruff runs after each edit; the full suite + coverage gates run before a task can finish.

## Conventions
- Conventional Commits; branches `feat/…`, `fix/…`, `chore/…`.
- Types everywhere (mypy strict on risk/execution/capital; `tsc` strict). Google-style docstrings on public APIs. Comments explain *why*.
- Unit tests: no live network, fixed seeds, frozen time. Brokers/Claude mocked or recorded.
