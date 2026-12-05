# 03 — Tech Stack & Monorepo

## 1. Language split (and why)
- **Python 3.12** for everything that touches markets: data, quant, backtesting, risk, execution, AI research. The quant ecosystem (pandas, numpy, vectorbt, statsmodels, broker SDKs) lives here, and the Anthropic Python SDK is first-class.
- **TypeScript** only for the web dashboard.
- **One backend language.** We do *not* add a Node backend. The dashboard talks to FastAPI through a generated, typed client. Fewer moving parts matters in a 2-week build.

## 2. Stack

| Layer | Choice | Why / alternatives |
|---|---|---|
| Monorepo (JS) | **pnpm workspaces + Turborepo** | Fast, cached builds. Alt: Nx (heavier) |
| Monorepo (Python) | **uv workspaces** | Very fast, lockfile, multi-package workspace, works well on Windows. Alt: Poetry (slower) |
| Task runner | Root `package.json` scripts calling turbo + uv (cross-platform; no `make` needed on Windows) | Alt: `just` |
| API | **FastAPI** + Pydantic v2 + Uvicorn | Async, OpenAPI out of the box |
| Engine scheduler | **APScheduler** inside the engine process; Redis Streams for events | Simple. Upgrade path: Temporal/Celery if needed |
| DB | **PostgreSQL 16 + TimescaleDB**, SQLAlchemy 2 + Alembic | Time-series bars + relational data in one DB |
| Cache / events | **Redis 7** | Pub/sub to WebSocket, locks, rate limits |
| Quant | pandas, numpy, **polars** (heavy screens), pandas-ta / TA-Lib, scipy, statsmodels | Standard |
| Backtesting | **vectorbt** (fast research) + our own event-driven simulator (same code as live) | Upgrade path: **NautilusTrader** (production-grade, Rust core) in v2 |
| AI | **Anthropic Python SDK**, `claude-opus-5-5` (adaptive thinking), structured outputs, web search/fetch server tools, Batches API, prompt caching | See doc 02 §4 |
| Web | **Next.js (App Router) + TypeScript + Tailwind + shadcn/ui**, responsive so it works on mobile browsers | Web first. Mobile later as a PWA, then React Native/Expo reusing the typed client |
| Charts | **TradingView Lightweight Charts** (open source) for candles, indicators and trade markers; **Apache ECharts** for analytics (heatmaps, distributions, treemaps) | Both fast with large live datasets |
| Live UI data | WebSocket from FastAPI (positions, P&L, fills) + order book and trades relayed from public exchange feeds | |
| Data fetching | TanStack Query + generated client (`openapi-typescript` + `openapi-fetch`) | End-to-end types |
| Auth | Single user: NextAuth credentials or a passkey, plus API token | It's your personal bot; keep it simple but locked down |
| Notifications | **Telegram Bot API** (alerts + inline approve/reject buttons), SMTP email backup | |
| Testing | pytest + pytest-cov + hypothesis + Testcontainers + VCR, Vitest (v8 coverage) + Playwright, diff-cover | **≥ 80% coverage everywhere, ≥ 95% on risk/execution/capital, enforced in CI** (doc 10) |
| Quality | ruff, mypy (strict for `risk`, `execution`, `capital`), ESLint, Prettier, pre-commit | |
| CI | GitHub Actions: lint, typecheck, tests, build images | |
| Deploy | Docker Compose on a VPS; Sentry; uptime check | |

## 3. Brokers & data (decided 2026-12-05: you live in Nigeria; markets are US stocks, crypto, forex)

Every broker and data source sits behind an adapter, so changing it later is a config change.

**No VPN for brokers.** Live accounts are opened under your real country of residence (Nigeria). Claiming US residency through a VPN breaks broker and exchange terms. It can get accounts frozen with funds inside, and US brokers check residency during KYC anyway. Using a VPN for your own privacy is fine. Using one to pretend you live somewhere else is not.

| Need | Recommendation | Notes |
|---|---|---|
| Paper trading (v1) | **Alpaca paper**: free, anyone worldwide can sign up, US stocks + crypto | No money and no KYC risk. This is all v1 needs |
| US stocks: live | **Interactive Brokers (IBKR)**: accepts Nigerian residents, has a full API, and also does forex | Confirm eligibility when you sign up. Alternative: Nigerian apps that resell US stocks (Bamboo, Trove, Chaka), but most of them have no public trading API |
| Forex: live (week 3+) | **IBKR** (same account as stocks) | OANDA may not onboard Nigerian residents. IBKR keeps it to one account and one adapter |
| Crypto: live | **CCXT adapter**. The exchange is picked at promotion time from venues that legally serve Nigeria. Shortlist to verify: Kraken, Bybit, OKX (international exchanges with good APIs and liquidity); Busha, Quidax (licensed by SEC Nigeria, thinner APIs) | Rules are changing (ISA 2025, SEC Nigeria licensing). Binance left Nigeria in 2024. We re-check before going live |
| Crypto market data (for the crypto UI) | **Public WebSocket feeds** (Kraken / Coinbase / Bybit) through CCXT: candles, trades, order book | Public data needs no account and no KYC |

### Changing country later
Moving country is a **config change, not a code change**. Each country gets a **venue profile** (`config/venues/<country>.yaml`) that maps each asset class to a broker adapter, plus account currency, tax-lot method and any local rules (e.g. leverage caps). Strategies, risk engine, research and UI never reference a broker directly.

Steps when you move: (1) open accounts with brokers that serve the new country, (2) add their API keys, (3) switch the active venue profile, (4) the bot flattens or transfers positions on the old venue (positions don't move automatically between brokers), and it re-runs reconciliation and a short paper check on the new venue before live orders resume. If the new country's broker already has an adapter (Alpaca, IBKR, any CCXT exchange) it's same-day. A brand-new broker means writing one adapter: roughly 1–2 days.
| Price data | Alpaca market data (free IEX feed; paid SIP for full volume) | Polygon.io, Tiingo, EODHD (paid, more history) |
| Fundamentals | Financial Modeling Prep or EODHD | SEC EDGAR XBRL (free, more work) |
| News | Alpaca News API (free with account) + SEC EDGAR filings (free) | Finnhub, Benzinga, NewsAPI |
| Macro | FRED API (free) | |
| Prototyping only | yfinance | ⚠️ Unofficial; never used in production paths |

**Note:** a paper-only Alpaca account gets the IEX data feed only. That's fine for daily bars on liquid names.

## 4. Repository layout

```
tradex/
├─ ai-docs/                      # research, plans, ADRs (this folder)
├─ apps/
│  ├─ web/                       # Next.js dashboard (TS)
│  ├─ api/                       # FastAPI service (Python)
│  └─ engine/                    # Trading engine worker: scheduler + orchestrator (Python)
├─ packages/
│  ├─ py/
│  │  ├─ core/                   # domain models (Pydantic), config, events, clock, logging
│  │  ├─ data/                   # provider adapters, ingestion, point-in-time store, data QA
│  │  ├─ quant/                  # indicators, factors, regime, strategies
│  │  ├─ research/               # Claude research agent, prompts, tools, schemas, scorecard
│  │  ├─ risk/                   # goals→profile, sizing, rules, circuit breakers
│  │  ├─ execution/              # broker adapters (alpaca, ccxt, sim), OMS, reconciliation
│  │  ├─ capital/                # capital cap, vault, sweeps, ledger, funding/payouts (doc 09)
│  │  ├─ backtest/               # event-driven simulator, walk-forward, metrics, reports
│  │  └─ db/                     # SQLAlchemy models, Alembic migrations, repositories
│  └─ ts/
│     ├─ api-client/             # generated from FastAPI OpenAPI (typed client)
│     └─ config/                 # shared tsconfig + Vitest coverage rules
├─ infra/
│  ├─ docker/                    # Dockerfiles
│  ├─ docker-compose.yml         # postgres+timescale, redis, api, engine, web
│  └─ docker-compose.dev.yml
├─ notebooks/                    # research notebooks (excluded from prod images)
├─ scripts/                      # one-off tools (backfill, seed, export)
├─ .github/workflows/            # CI
├─ pyproject.toml                # uv workspace root
├─ uv.lock
├─ package.json                  # root scripts (dev, test, lint, build)
├─ pnpm-workspace.yaml
├─ turbo.json
├─ .env.example
└─ README.md
```

Dependency rule (enforced with import-linter): `core` ← `data`, `quant`, `risk`, `capital`, `execution`, `research`, `backtest` ← `apps/*`. `risk` depends only on `core`, which keeps it pure and testable. `research` can **never** import `execution`.

## 5. Configuration
- `config/*.yaml` + env vars, validated by Pydantic Settings.
- `TRADING_MODE = backtest | paper | live`. `live` needs an explicit second flag (`LIVE_TRADING_CONFIRMED=true`) and live keys. Defaults to `paper`.
- Risk limits live in the DB (editable on the dashboard), with **hard caps in code** that the UI can't exceed (e.g. max risk per trade ≤ 2%).

## 6. Running costs (rough monthly estimate; check current pricing)
| Item | Estimate |
|---|---|
| VPS | $10–30 |
| Market/fundamental data | $0 (free tiers) to ~$30–80 for a paid fundamentals/data plan |
| Claude API | Depends on universe and depth. With Opus 5.5 ($4 / $20 per million input/output tokens) a web-researched deep dive is roughly $0.30–0.80. 15 deep dives per trading day plus an overnight news batch (50% batch discount) comes to roughly **$120–250/month**. Fewer deep dives (top 5) or Haiku for bulk tagging brings that well under $100. A configurable daily spend cap prevents surprises |
| Broker | $0 commissions (Alpaca); spreads/fees apply for crypto |
