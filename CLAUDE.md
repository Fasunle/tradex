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
To be filled in on Day 1 (install, dev, test, coverage, lint, typecheck, run).

## Conventions
- Conventional Commits; branches `feat/…`, `fix/…`, `chore/…`.
- Types everywhere (mypy strict on risk/execution/capital; `tsc` strict). Google-style docstrings on public APIs. Comments explain *why*.
- Unit tests: no live network, fixed seeds, frozen time. Brokers/Claude mocked or recorded.
