# 02 — Architecture

## 1. Design principles
1. **The LLM is an analyst, not the trigger.** Only deterministic code creates orders.
2. **Risk has the final word.** Every order passes the risk engine. Its limits come from your goals and can't be overridden at runtime by any AI output.
3. **Same code in backtest, paper, and live.** Only the `MarketData` and `Broker` adapters change.
4. **Everything is explainable and auditable.** Each decision stores its inputs, signals, LLM thesis, risk checks, and outcome.
5. **Fail safe.** Stale data, broker errors, LLM errors, or a mismatch with broker positions → stop opening new positions and alert you. Never "guess".
6. **Measure everything.** Strategies, research calls, and the LLM overlay each get their own performance scorecard.

## 2. System overview

```mermaid
flowchart LR
  subgraph Sources
    MD[Market data<br/>bars, quotes]
    NW[News & filings<br/>SEC EDGAR, news API]
    FD[Fundamentals<br/>& macro FRED]
  end

  subgraph Engine["Python trading engine"]
    ING[Ingestion &<br/>point-in-time store]
    SCR[Asset research engine<br/>screener + factor scores]
    RA[Claude research agent<br/>deep dives + thesis]
    STR[Strategies<br/>trend, mean-reversion]
    ORC[Decision orchestrator]
    RISK[Risk engine<br/>deterministic]
    OMS[Order mgmt &<br/>reconciliation]
    BT[Backtester /<br/>walk-forward]
  end

  subgraph Storage
    PG[(Postgres +<br/>TimescaleDB)]
    RD[(Redis<br/>events / cache)]
  end

  BRK[Broker API<br/>paper / live]
  API[FastAPI<br/>REST + WebSocket]
  WEB[Next.js dashboard]
  TG[Telegram / email<br/>alerts & approvals]

  MD & NW & FD --> ING --> PG
  PG --> SCR --> RA --> ORC
  PG --> STR --> ORC
  ORC --> RISK --> OMS <--> BRK
  BT -. same code .- STR & RISK
  Engine <--> RD
  PG <--> API <--> WEB
  RD --> API
  ORC --> TG
  TG -->|approve / reject| API
```

## 3. Components

### 3.1 Ingestion & data store
- Pulls daily (and optionally hourly) bars, corporate actions, fundamentals, news, and filings on a schedule.
- Stores everything **point-in-time** (`as_of` timestamps) so backtests only see what was known at that moment.
- Data quality checks: gaps, splits, stale prices, outliers. A failed check marks the symbol as untradeable for the day.

### 3.2 Asset research engine (detail in doc 05)
- **Stage 1, quant screen (deterministic, nightly):** universe → liquidity filters → factor scores (momentum, trend, relative strength, volatility, quality, value, earnings revisions) → market regime overlay → ranked shortlist.
- **Stage 2, AI deep dive (Claude):** for the top N, read recent news, filings, and earnings, run a bull-vs-bear analysis, and output a structured, cited **Research Report** (catalysts, risks, conviction 1–5, invalidation condition, event calendar).
- **Stage 3, scorecard:** every report is tracked forward to measure whether the research works.

### 3.3 Strategies
A pure function interface. Strategies return target *signals*, never orders:

```python
class Strategy(Protocol):
    id: str
    def generate(self, ctx: MarketContext) -> list[Signal]: ...
# Signal = (symbol, direction, strength 0..1, horizon, stop_hint, reason)
```

MVP strategies:
1. **Trend/momentum rotation:** hold the top-ranked assets that are above their 200-day trend; rebalance weekly.
2. **Pullback-in-uptrend mean reversion:** buy short-term oversold readings (e.g. RSI(2), z-score) on assets in a long-term uptrend; exit on reversion or after a time limit.
3. **Market regime filter** (applies to all): risk-on/risk-off based on index trend + volatility (e.g. SPY vs 200-day moving average, VIX level). Cuts exposure in risk-off.

### 3.4 Decision orchestrator
A **code-controlled workflow** (not a free-roaming agent):

```
for each rebalance / signal event:
  signals   = strategies.generate(ctx)
  research  = latest ResearchReport per symbol (if any, not stale)
  proposals = fuse(signals, research)      # LLM can: confirm, downsize, veto. Never upsize past the quant cap.
  for p in proposals:
     decision = risk_engine.evaluate(p, portfolio, limits)   # size, approve/reject + reasons
     log(decision)
     if approved:
        if autonomy == L1: queue_for_approval(decision)      # dashboard / Telegram
        if autonomy >= L2: oms.submit(decision.order)
```

The LLM's role in `fuse` is bounded: it returns a structured verdict `{confirm | downsize(x%) | veto, reasons, citations}`, validated against a schema. Invalid or missing output → fall back to quant-only with a reduced size.

### 3.5 Risk engine (detail in doc 04)
Pure, deterministic, heavily unit-tested Python. Inputs: proposal, portfolio state, limits derived from goals. Outputs: approved quantity (may be 0), stop-loss and take-profit levels, and a list of rule results. It also runs **portfolio-level circuit breakers** (daily loss, drawdown, too many errors) that can halt all trading.

### 3.6 Order management (OMS) & execution
- Broker adapter interface: `submit`, `cancel`, `positions`, `account`, `stream_fills`.
- Default order types: limit orders with a price band; attached stop-loss (bracket/OCO where the broker supports it).
- **Idempotent** client order IDs (no duplicate orders on retry).
- **Reconciliation loop:** every N minutes, compare internal positions with the broker. Any mismatch halts new entries and alerts you.

### 3.7 Backtester & walk-forward
- **Fast research mode:** vectorbt for parameter sweeps and screens.
- **Fidelity mode:** a small event-driven simulator that runs the *same* Strategy + Risk engine code, with commissions, slippage, and a delay before fills.
- **Walk-forward validation:** optimize on window *t*, test on window *t+1*, roll forward. We only report out-of-sample results.
- The LLM layer is **excluded** from historical backtests (see doc 01 §1.2) and evaluated forward only.

### 3.8 API, dashboard & notifications
- **FastAPI**: REST + WebSocket (live P&L, positions, decision stream). An OpenAPI schema generates the typed TS client.
- **Next.js dashboard**: goals & risk setup, portfolio, research reports, trade proposals (approve/reject), backtest results, audit log, **kill switch**.
- **Telegram bot** (recommended) for alerts and one-tap approvals on your phone; email as a backup.

### 3.9 Bots, concurrent trades & real-time monitoring
**A "bot" = one strategy × one market × its own capital allocation**, e.g. "Momentum · US stocks · $3,000" or "Mean reversion · crypto · $1,500". You can run several bots at once, and each bot can hold several positions at once.

- **Per-bot controls:** capital allocation (its own capital cap), max open positions, risk per trade, autonomy level (L0–L3), schedule, and pause/resume/flatten for that bot only. Creating a bot or raising its allocation is a sensitive action (re-authentication + alert, doc 08).
- **Two layers of limits:** each bot has its own limits, **and** the shared portfolio risk engine checks every order against account-wide limits (total exposure ≤ trading capital, correlation/sector/asset limits, daily-loss breaker). The sum of bot allocations can never exceed trading capital. Two bots can't stack up hidden risk in the same asset. If both want BTC, the combined position is capped.
- **No race conditions on money:** bots generate signals in parallel, but every order passes one **serialized risk gate**. It atomically reserves capital and exposure before the order is sent, and releases the reservation if the order is rejected or cancelled. Two bots can never both pass the check and together exceed a limit. Property and concurrency tests cover this (doc 10 §2a).
- **Concurrency model:** async workers per venue (IBKR, crypto exchange) and per bot, a shared OMS that respects each broker's rate limits (queued with backoff), and a Redis event bus. A crash in one bot pauses that bot and alerts you. It doesn't affect the others. Scaling path: more workers on the same server first, then move the engine to its own server, then one worker process per venue (no code change: workers are already separate).
- **Practical limits:** the number of concurrent trades is limited by **capital and risk**, not software. More positions means smaller positions. The defaults cap open positions per bot and in total, and correlated positions count together.

**Real-time monitoring**
- **Bots overview page:** a card per bot with live status (🟢 running · 🟡 drifting · ⏸ paused · 🔴 halted), allocation used, open positions, today's P&L, health vs its backtest (doc 04 §7), and pause/flatten buttons.
- **Bot detail page:** its open positions (live price, unrealized P&L, distance to stop/target, time in trade, the thesis), pending orders, trade history, the reasons behind each decision, and its own performance analytics.
- **Live trade view:** each open trade on a live chart with entry, stop and target lines (crypto screen + stocks).
- **Live event feed:** signals, risk approvals/vetoes, orders, fills, stop moves and exits as they happen, filterable by bot.
- **Transport:** WebSocket from FastAPI fed by the Redis event bus. Prices are throttled to ~1 update/second per symbol, and order/fill events are sent immediately. Reconnects resync automatically from a snapshot, so the UI never shows stale state without a "reconnecting" banner.
- **Alerts** (dashboard + Telegram from weeks 3–4, email backup): trade opened/closed, stop hit, bot paused or halted, limit near breach, health status change. You choose which alerts each bot sends.

## 4. Where Claude is used

| Task | Pattern | Model | Notes |
|---|---|---|---|
| Asset deep-dive research (news, filings, web) | **Agent**: Claude picks its own tool calls (web search/fetch, our data tools) | `claude-opus-5-5`, effort `high` | Structured `ResearchReport` output with citations. See decision D5 in doc 07 for hosting |
| Bulk news tagging / sentiment for the full universe | Single calls, **Batches API** (50% cheaper, async overnight) | Default `claude-opus-5-5`; optional cheaper `claude-haiku-5-5` (your call, D6) | Runs nightly, not latency sensitive |
| Trade overlay verdict (confirm / downsize / veto) | Single call with **structured outputs** | `claude-opus-5-5` | Schema-validated; fail-safe fallback |
| Explanations, daily briefing, "why did you do that?" chat | Single call / streaming | `claude-opus-5-5` | Reads the audit log |

Cost controls: prompt caching for the stable system prompts and tool definitions, the Batches API for overnight work, a token budget per run, and a daily spend cap in config.

**Safety: prompt injection.** News articles and web pages are untrusted input. The research agent has **no order-placing tools**. Its output is schema-validated data, and the risk engine ignores anything that isn't a valid verdict. Hostile text in a news article can at most produce a bad research note, never a trade beyond the limits.

## 5. Scheduling (daily cycle, US equities example; times ET)
| Time | Job |
|---|---|
| 18:00 | Ingest end-of-day bars, corporate actions, fundamentals |
| 18:30 | Quant screen & factor scores; regime update |
| 19:00 | Submit overnight news-tagging batch; research agent deep dives on the top N |
| 07:30 | Pre-market: refresh news on holdings/candidates; generate proposals; risk evaluation |
| 08:00 | Send proposals/briefing to dashboard + Telegram (L1) |
| 09:35 | Submit approved orders (after opening volatility) |
| Every 5 min (market hours) | Reconciliation, stop monitoring, circuit breakers |
| 16:15 | Daily P&L, scorecard updates, daily report |

Crypto runs 24/7 on its own schedule (e.g. every 4h).

## 6. Data model (core tables)
`bots` (strategy, market, allocation, limits, autonomy, status), `capital_reservations`, `instruments`, `bars` (Timescale hypertable), `fundamentals_pit`, `news_items`, `factor_scores`, `research_reports`, `research_scorecard`, `goals`, `risk_profiles`, `signals`, `proposals`, `risk_decisions`, `orders`, `fills`, `positions_snapshot`, `equity_curve` (all tagged with `bot_id`), `audit_log`, `llm_calls` (tokens, cost, latency).

## 7. Deployment
- **Dev:** Windows + Docker Desktop (Postgres/Timescale, Redis), `uv` for Python, `pnpm` for JS.
- **Prod (single small VPS is enough):** Docker Compose on a ~2 vCPU / 4 GB VPS (Hetzner, DigitalOcean, Fly.io, or Railway). Engine, API, web, Postgres, and Redis in containers; nightly DB backups; uptime monitoring.
- **Secrets & security:** see [doc 08](08-security.md). Short version: keys with withdrawals disabled, locked to the server's IP address and encrypted; separate paper/live keys; live keys only on the prod host; 2FA everywhere.
- **Observability:** structured JSON logs, Sentry for errors, a health endpoint, and a heartbeat alert if the engine stops reporting.
