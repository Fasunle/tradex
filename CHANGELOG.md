# Changelog

All notable changes are documented here. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versioning: [SemVer](https://semver.org/).

## [Unreleased]

### Added
- Monorepo foundation (spec 001): uv workspace, `tradex-core` (settings with the live-trading double guard, JSON logging with secret redaction, clock, exact `Money`/`Quantity` types with round-toward-less-risk helpers, audit hash chain), `tradex-db` (foundation tables, append-only capital ledger, first migration), `tradex-api` (FastAPI `/health`, `/ready`, security headers).
- Dev infrastructure: Postgres 16 + TimescaleDB and Redis 7 via Docker Compose (localhost only).
- Quality gates: ruff, mypy strict, pytest + hypothesis, 80% / 95% coverage gates, import-linter, pre-commit with gitleaks, GitHub Actions CI with pip-audit and bandit, Claude Code hooks.
- SDLC scaffolding: spec/ADR templates, ADR 0001, PR template.
