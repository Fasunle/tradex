# 06 — Implementation Plan (2 weeks)

## What "done in 2 weeks" means
**In scope (v1 by day 14):** a fully working **paper-trading** system for **US stocks/ETFs + crypto** (Alpaca paper; crypto market data from public exchange feeds): data pipeline, asset research engine with Claude deep dives, two backtested strategies, risk engine with your goals and limits, L0–L2 autonomy, web dashboard with **performance analytics** (doc 04 §7) and an **advanced crypto screen**, deployed to a VPS and running 24/7 (crypto never closes).

**Weeks 3–4 (scoped 2026-12-05):** forex (IBKR adapter, FX strategies, session-aware risk rules), Telegram alerts and approvals, IBKR live adapter for stocks.

**Explicitly not in v1:** real-money trading (gated by doc 04 §5, needs ≥ 4 weeks of paper results), intraday/HFT, options, forex (weeks 3–4), mobile app (web is responsive; native app later), shorting, leverage, ML/RL price models, multi-user.

Realism check: two weeks is enough to build this **well** only if scope stays fixed. Anything new goes into a v2 backlog.

## Milestones
| Milestone | Day | Exit criteria |
|---|---|---|
| M1: Foundation | 2 | Monorepo runs with one command; DB migrated; 5+ years of daily bars ingested for the universe |
| M2: Quant core | 5 | Strategies + risk engine + backtester produce a walk-forward report; risk engine ≥ 95% test coverage; all packages ≥ 80% |
| M3: AI research | 7 | Nightly screen + Claude deep dives produce valid ResearchReports with citations; scorecard tracking |
| M4: Trading loop | 9 | End-to-end paper trades: signal → research overlay → risk → order → fill → reconciliation |
| M5: Product | 12 | Dashboard (goals, portfolio, proposals, research, backtests, audit, kill switch) + performance analytics + crypto screen |
| M6: Live on paper | 14 | Deployed to VPS, schedules running, monitoring/alerts, runbook written |

## Day-by-day

### Week 1: engine
**Day 1: Monorepo & infrastructure**
- uv workspace + pnpm/Turborepo, package skeletons per doc 03 §4, import-linter rules.
- Docker Compose: Postgres + TimescaleDB, Redis. Pydantic settings, structured logging.
- SQLAlchemy models + first Alembic migration (core tables, doc 02 §6).
- CI (lint, typecheck, test), pre-commit, `.env.example`.
- SDLC setup (doc 10): `Money`/`Decimal` types and the money-path package list, mutmut config, coverage thresholds (80% / 95%) + diff-cover in CI, PR template, spec/ADR templates, `CHANGELOG.md`, Claude Code hooks (format/lint on edit, tests + coverage before a task is done), CLAUDE.md commands filled in.
- Security baseline (doc 08): encrypted secrets (SOPS), gitleaks, pip-audit/pnpm audit, bandit/semgrep, log redaction.

**Day 2: Data layer**
- `MarketData` interface; Alpaca adapter (bars, assets, news), FRED, EDGAR client; crypto via CCXT (historical bars + live public WebSocket: candles, trades, order book).
- Instrument model supports `asset_class = equity | crypto | fx` from day 1 (24/7 sessions, fractional sizes, quote currency), so adding forex is a new adapter, not a refactor.
- Backfill script (5–10 years of daily bars), incremental daily ingestion, corporate-action handling, data QA checks.
- Universe management (index constituents + ETF list).

**Day 3: Quant library & backtester**
- Indicators, factor computations (doc 05 §2), regime model.
- Strategy interface + Trend/Momentum Rotation + Pullback Mean Reversion.
- Event-driven simulator (fills, slippage, commissions, next-bar execution) + metrics module; vectorbt sweep notebook.

**Day 4: Risk engine**
- Goals → risk profile mapping, hard caps, position sizing (doc 04 §3), pre-trade checks (§4), circuit breakers.
- Property-based tests (hypothesis): "no sequence of inputs can produce an order exceeding the caps".
- Goal feasibility check + Monte Carlo.
- Bot model: per-bot allocation and limits on top of portfolio limits; **serialized risk gate with atomic capital/exposure reservation**; concurrency tests (many bots firing at once can never exceed limits).
- Capital cap as a hard limit, vault accounting, sweep rules on realized P&L (doc 09), with the property test "exposure can never exceed trading capital".

**Day 5: Walk-forward validation**
- Walk-forward runner, out-of-sample report (equity curve, drawdown, Sharpe, turnover, costs), parameter robustness heatmaps.
- Factor IC / decile analysis to set the screener weights.
- **Checkpoint review with you:** backtest results; go/no-go on the strategy mix.

**Day 6: Research agent (Claude)**
- Research tools: `get_quant_profile`, `get_price_history`, `get_news`, `get_filings`, `get_earnings_calendar` + web search/fetch.
- System prompt (bull/bear, citation rules, injection resistance), `ResearchReport` schema with structured outputs, retries, cost/token logging, daily spend cap, prompt caching.

**Day 7: Research engine end-to-end**
- Nightly pipeline: screen → news batch tagging (Batches API) → top-N deep dives → ranked watchlist.
- Scorecard job (forward returns per report). On-demand "research SYMBOL" endpoint.
- Evaluate 20 reports by hand for quality; tune the prompts.

### Week 2: trading loop & product
**Day 8: Execution & OMS**
- Broker interface; Alpaca paper adapter (bracket orders, idempotent IDs, fill streaming), simulated broker for tests.
- Reconciliation loop; error handling and fail-safe halts.
- Async workers per venue and per bot; OMS queue respecting broker rate limits; a failing bot pauses itself without affecting the others.
- Balance reconciliation and detection of external deposits/withdrawals (doc 09).
- Order-rate limits and duplicate-order protection. Key permission check at startup: refuse to run if a key can withdraw.

**Day 9: Orchestrator & scheduler**
- Signal + research fusion with the bounded LLM verdict; proposals; autonomy modes L0–L2; approval queue.
- APScheduler jobs (doc 02 §5); Redis event stream; end-to-end paper trade test.

**Day 10: API**
- FastAPI endpoints: goals/profile, portfolio, positions, proposals (approve/reject), research, backtests, audit log, controls (pause/flatten/halt), **analytics** (metrics, attribution, drift vs backtest), WebSocket stream (P&L, fills, crypto order book/trades relay).
- Bot endpoints (create/configure/pause/resume/flatten per bot). WebSocket event stream tagged by bot (signals, risk decisions, orders, fills, P&L), with snapshot resync on reconnect.
- Capital, sweep and payout endpoints; approval flow for cap raises, vault unlocks and deposits (doc 09).
- Security (doc 08 §2.3): passkey or password + TOTP, re-authentication for sensitive actions, rate limits, CSRF/CORS/headers, hash-chained audit log.
- Generate the TS client.

**Day 11: Dashboard I**
- (The Next.js app, app shell, shared TS config and generated API client already exist from Day 1.) Auth, shadcn/ui setup, Goal/Risk wizard with feasibility output, Portfolio overview (equity vs benchmark, drawdown, positions, goal progress), Proposals inbox with approve/reject and the full thesis.

**Day 12: Dashboard II: analytics + crypto**
- **Bots overview + bot detail pages** (doc 02 §3.9): live status cards, open positions with live P&L and stop/target distance, live event feed, per-bot pause/flatten.
- **Performance analytics page** (doc 04 §7): health panel with 🟢🟡🔴 per strategy/market, suggested actions, metrics, attribution, drift bands, and the charts listed there.
- **Advanced crypto screen:** live candlestick chart (Lightweight Charts) with indicators and the bot's entries/exits/stops drawn on it, order book + depth chart, recent trades, open positions with live P&L, and the bot's reasoning for each position.
- **Capital & payouts page** (doc 09 §6): trading capital, vault and paid out; returns excluding deposits; sweep history; simulated deposits/withdrawals in paper mode.
- Research page (watchlist, report detail with sources, scorecard), Backtest viewer, Audit log, Kill-switch controls (kept simple).

**Day 13: Hardening**
- Security drills (doc 08 §4): key revocation, brute-force login, Telegram from a stranger's chat, clean dependency scan.
- Failure drills: broker down, stale data, LLM timeout or invalid output, DB restart, duplicate fills, daily-loss breaker, kill switch.
- Coverage audit (gates have held all along; this pass checks test *quality* on weak spots), mypy strict on risk/execution/capital, load the full universe, cost check on Claude usage.

**Day 14: Deploy & go live on paper**
- VPS setup (Germany/Singapore region; SSH keys only, firewall, no public DB/Redis, auto-updates), Docker Compose prod, TLS, encrypted off-server backups, Sentry, uptime/heartbeat alerts.
- Runbook (`ai-docs/runbook.md`): daily checks, incident handling, how to restart after a halt, promotion checklist.
- Start the paper-trading evaluation period (doc 04 §5).

## After day 14 (recommended roadmap)
| When | What |
|---|---|
| Weeks 3–4 | Forex via IBKR (paper), Telegram bot (including payout reminders), IBKR live adapter for stocks |
| Weeks 3–6 | Paper trading at L1 → L2; weekly review of the scorecard and strategy metrics; bug fixes |
| Week 6–8 | Promotion review → live with 25% of capital if the gates pass |
| v2 backlog | IBKR adapter / NautilusTrader migration, more strategies (sector rotation, earnings drift), portfolio optimizer, options hedging, ML ranking model trained on scorecard data, mobile (PWA first, then React Native/Expo) |

## Working agreement
- Every task follows the SDLC workflow in [doc 10](10-development-workflow.md): spec → tests first → implement → **refactor** → verify → review → document → PR. The full test suite passes at the end of every step.
- Money paths (doc 10 §2a) follow the extra rules: your approval on the spec and PR, mutation testing, property tests for the money invariants, `Decimal`/`Money` types, feature flags.
- **Coverage gate from Day 1:** ≥ 80% line and branch coverage for every package (≥ 95% for risk/execution/capital) and ≥ 80% on changed lines. CI blocks merges below it. This holds every day of the build, not just at the end.
- Each day ends with a working, committed increment and a short note in `ai-docs/progress/day-NN.md`.
- Architecture decisions are recorded as ADRs in `ai-docs/adr/`; features get a spec in `ai-docs/specs/`.
- Docs, docstrings and `CHANGELOG.md` are updated in the same PR as the code.
