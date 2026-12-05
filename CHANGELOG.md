# Changelog

All notable changes are documented here. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versioning: [SemVer](https://semver.org/).

## [Unreleased]

### Added
- Monorepo foundation (spec 001): uv workspace, `tradex-core` (settings with the live-trading double guard, JSON logging with secret redaction, clock, exact `Money`/`Quantity` types with round-toward-less-risk helpers, audit hash chain), `tradex-db` (foundation tables, append-only capital ledger, first migration), `tradex-api` (FastAPI `/health`, `/ready`, security headers).
- Dev infrastructure: Postgres 16 + TimescaleDB and Redis 7 via Docker Compose (localhost only).
- Quality gates: ruff, mypy strict, pytest + hypothesis, 80% / 95% coverage gates, import-linter, pre-commit with gitleaks, GitHub Actions CI with pip-audit and bandit, Claude Code hooks.
- SDLC scaffolding: spec/ADR templates, ADR 0001, PR template.
- Web app `apps/web` (Next.js 16 App Router, TypeScript strict, Tailwind 4): app shell with sidebar navigation, paper-trading badge, Overview page with a live system-status card, security headers; Vitest + Testing Library with 80% coverage thresholds.
- `@tradex/config` (shared tsconfig + Vitest coverage rules) and `@tradex/api-client` (typed client generated from the FastAPI OpenAPI schema).
- Root `pnpm` scripts that run both sides (`pnpm check`, `lint:py|ts`, `test:py|ts`, ...); CI jobs for the frontend and for API-client drift; READMEs for every app and package.
- Data layer (spec 002): market domain types in `tradex_core.market`; `tradex-data` with Alpaca (stocks, adjusted bars, news), CCXT (crypto, public data), FRED and SEC EDGAR clients, shared retrying HTTP layer, data QA (errors block, warnings report), versioned universe YAML and an ingestor with overlap-based re-adjustment detection.
- `bars` TimescaleDB hypertable (migration 0002) and `SqlBarStore` (idempotent upserts, Postgres + SQLite).
- `apps/engine` with the `backfill` CLI (`pnpm backfill`).
- Alpaca crypto data (no keys for bars) and crypto trading rules from Alpaca's assets API; `InstrumentSpec.min_qty`; migration 0003 makes instrument trading rules nullable (NULL = not tradable). Default universe crypto venue is Alpaca.
- Quant library (spec 003): `tradex-quant` with causal indicators, price-based factor scores, regime model, `Strategy` interface, trend/momentum rotation and pullback mean reversion; `tradex-backtest` with an event-driven simulator (next-open fills, slippage, commissions, stops, time exits, mixed calendars), Decimal accounting, metrics and parameter sweeps; `pnpm backtest`. ADR 0002 (numeric policy).
- `pnpm backfill --full` re-downloads history from `--since`; reports say why a full refresh happened.
- Risk engine and capital accounting (spec 004, money path): `tradex-risk` with hard caps, risk profiles and goal-based kill switch, sizing as the minimum of the risk/volatility/concentration/capital-cap/bot/liquidity/cash limits, logged pre-trade checks, circuit breakers (daily, weekly, drawdown cut, kill switch, error halt), a serialized `RiskGate` with atomic reservations, bots with allocations, and a Monte Carlo goal-feasibility check; `tradex-capital` with an append-only double-entry ledger (trading capital, vault, paid out), sweep rules on realized P&L, approval-gated cap raises and withdrawal handling. `RiskEngineSizer` and `pnpm backtest --risk-level`. `TRADEX_RISK_ENGINE_LIVE_ENABLED` flag (default off). CI mutation-testing job for money paths (`scripts/check_mutation.py`).
- Walk-forward validation (spec 005): `tradex_backtest.walkforward` (rolling folds, out-of-sample stitching), `tradex_backtest.robustness` (parameter heatmaps, plateau vs spike), `tradex_quant.analysis` (factor rank IC, t-stat, quantile spreads); `pnpm walkforward` and `pnpm factors` with markdown reports.
- Research agent (spec 006, ADR 0003): `tradex-research` with a self-hosted Claude tool-use loop (Opus 5.5, structured outputs into a validated `ResearchReport` with bull and bear cases), read-only tools only (quant profile, price history, news, filings, earnings calendar, plus web search and fetch), untrusted-data fencing against prompt injection, a citation check against retrieved URLs, prompt caching, and a spend cap ($150/month enforced per day, reserved before every request, append-only JSONL spend ledger). `pnpm research SYMBOL`.
- Research engine end to end (spec 007): overnight news tagging with Claude Haiku 5.5 through the Batches API (`NewsTagger`, half price, budget-reserved), `NightlyPipeline` (screen → news → top-N deep dives with a per-day report cache → ranked watchlist, `avoid` listed apart), research scorecard (forward 5/20/60-day excess returns, hit rate by verdict and conviction), `research_reports` table (migration 0004) with `SqlResearchStore`; `pnpm research:nightly`, `pnpm scorecard`; `pnpm research` now stores its report.
- Execution and OMS (spec 008, money path): `tradex-execution` with validated order requests, a forward-only order state machine, deterministic client order ids, banded limit entries with attached stops, an `OrderManager` (idempotent submit, query-before-retry, never a blind resubmit, risk-gate commit/release exactly once, token-bucket rate limits, one working entry per bot and instrument, bracket-leg adoption and OMS-placed crypto stops with `unprotected` alerts, restart recovery), position and cash reconciliation (halts entries via the new `reconciliation` breaker; external deposits/withdrawals go to `CapitalBook`), per-bot isolation (`BotSupervisor`), `SimulatedBroker`, `AlpacaBroker` (paper by default) and a start-up key check that refuses withdrawal-capable keys. Migration 0005 (`orders`, `fills`, `external_transfers`, `positions` view, `capital_ledger.seq/occurred_at`); engine `SqlOrderStore`, `SqlLedgerStore`, `SqlTransferLog`; `TRADEX_EXECUTION_LIVE_ENABLED` flag (default off); `pnpm broker-check`.
- Decision orchestrator (spec 009, money path): `tradex-orchestrator` with signal + research fusion (stored report → confirm/downsize/veto; the LLM can only reduce size; exits never blocked), per-bot autonomy L0–L2, an approval queue that holds risk reservations (fresh-price band check, expiry, restart expiry), and `TradingCycle`. Engine: `pnpm engine` (APScheduler jobs for crypto/equity cycles, OMS sync, reconciliation, approval expiry, nightly research sidecar, daily summary), Redis event stream `tradex:events`, `StoreMarketView` (live latest-trade prices with a last-close fallback), migration 0006 (`proposals`). `AlpacaMarketData.latest_price`; `tradex_backtest.risk_sizer.market_info` is public so paper sizes like the backtest.

### Changed
- ADR 0003 accepted: the research engine is a sidecar (same process now, DB-only contract, can be split out later).
- `bots.allocation` is mapped with the exact numeric type.
- `capital_ledger.amount` is mapped with the exact numeric type (same `NUMERIC(28,10)` on Postgres; exact on SQLite tests).
- `tradex_core.money.to_decimal` is now public (was `_to_decimal`); market types reuse it.
- `tradex_db` models use `tradex_core.market.AssetClass` (one enum for the whole system).

### Removed
- `TRADEX_CRYPTO_VENUE` setting (unused; the universe file decides venues).
- Repository organized into a shared `apps/` + `packages/{py,ts}/` layout with clear language boundaries (ADR 0001 updated).
- Claude Code stop hook also runs TypeScript types and tests when frontend files change.
