# 009 — Decision orchestrator, autonomy & scheduler

Status: approved by the user 2026-12-05 · Owner: Claude · Date: 2026-12-05 · **Money path: yes** (decides what reaches the risk gate and, at L2, the OMS)

## Goal
Day 9 of doc 06. Run the trading loop of doc 02 §3.4 on a schedule: strategy signals + the latest research → proposals → the serialized risk gate → (L1) your approval queue or (L2) the OMS. Paper only. Prove it end to end with the simulated broker: signal → approval → order → fill → protective stop → reconciliation.

## Acceptance criteria
### Fusion (signals + research → proposals), `tradex_orchestrator.fusion`
- [x] Each entry signal becomes a risk `Proposal` with `strength` = the signal's strength, `stop` = its stop hint, `regime_multiplier` = the regime model's exposure multiplier (0.5 in risk-off, 1 otherwise; the backtest sizer uses the same number), and an **LLM verdict derived from the latest stored research report** for that symbol (doc 04 §3.5: the LLM can only reduce size):

  | Latest report (fresh) | Verdict | Size factor |
  |---|---|---|
  | bullish, conviction ≥ 3, no red flags | confirm | 1.0 |
  | bullish with conviction < 3 or any red flag, or neutral | downsize | 0.5 |
  | bearish or avoid | veto | 0 (no proposal reaches the gate) |
  | none, stale (older than its horizon or 7 days) or unparseable | downsize | 0.5 (quant-only, reduced, doc 02 §3.4) |
- [x] No live LLM call in the trading path (the report was written overnight within the budget). A per-trade overlay call can be added later behind its own flag.
- [x] Exit signals (and a held symbol whose report turned bearish/avoid) become exit proposals. Exits are never vetoed or downsized.
- [x] An entry without a stop hint is dropped (the risk engine would reject it anyway; logged as `no_stop`).

### Autonomy per bot (L0–L2), `tradex_orchestrator.autonomy`
- [x] **L0 research only:** proposals are evaluated and logged; nothing is reserved or sent.
- [x] **L1 propose & approve (default):** approved entries go to the **approval queue** with their risk reservation held, so two pending proposals can never together exceed a limit. You approve or reject; unanswered proposals **expire** (default 4 h, crypto 1 h) and the reservation is released.
- [x] **L2 auto within limits:** approved entries go straight to the OMS.
- [x] **Exits and protective stops never wait for approval** at L1/L2 (they only reduce risk). At L0 nothing is sent.
- [x] L3 is out of scope. Raising a bot's autonomy is a sensitive action (re-authentication in the API, Day 10); the orchestrator just reads it.

### Approval queue, `tradex_orchestrator.approvals`
- [x] Approve → the order is built from the decision with a **fresh last price**; if the price moved more than the price band since the decision, the proposal is marked `stale`, the reservation is released, and it is re-proposed next cycle. Approving twice or approving an expired/rejected item does nothing (idempotent).
- [x] Reject or expiry → `release` the reservation exactly once.
- [x] Every transition is an event and an audit entry; the queue survives restarts (`proposals` table, migration 0006). Risk-gate reservations are in memory, so on start-up still-pending proposals are expired with the reason `restart` and re-proposed by the next cycle (never an order without a live reservation).

### Trading cycle & scheduler
- [x] `TradingCycle.run(bot)`: bars → strategy → fusion → `evaluate_and_reserve` → route by autonomy. One failing bot is halted alone (`BotSupervisor`).
- [x] APScheduler jobs (doc 02 §5, times ET): crypto cycle every 4 h; equities cycle 09:35 on trading days; OMS sync every minute; reconciliation every 5 min (crypto 24/7, stocks in market hours); approval expiry every minute; research nightly 19:00 (the research sidecar, ADR 0003); daily summary 16:15. `max_instances=1` and `coalesce=True` per job, so a slow job never overlaps itself.
- [x] Redis event stream: every event (signal, risk decision, proposal, order, fill, alert) is appended to `tradex:events` (capped) for the API/WebSocket on Day 10. Redis down → events still go to the log; trading continues; an alert is raised.

### End-to-end paper test
- [x] Synthetic bars + `SimulatedBroker` + real `RiskGate` + OMS + orchestrator: L2 entry → fill → stop at the broker → reconciliation clean; L1 entry → queued → approve → fill; L1 reject and expiry → reservation released; a vetoed symbol never reaches the gate; a bot that raises is halted and the others keep trading.

## Design
```
tradex_quant (signals) ─┐
engine: report→ReportView┼─> tradex_orchestrator (fusion, autonomy, approvals, cycle) ─> tradex_risk (gate) ─> tradex_execution (OMS)
stored reports (DB) ────┘
tradex_engine: scheduler (APScheduler), Redis event sink, DB stores, wiring
```
- New package `packages/py/orchestrator` (`tradex_orchestrator`), money-path globs (≥ 95% coverage, mutation in CI, mypy strict). It may import core, quant, risk and execution only. It has its own `ReportView` (verdict, conviction, red flags, as-of, horizon); the engine maps stored reports onto it, so the money path never imports the research (LLM) package. Risk/capital/execution never import it, and research never imports it.
- Pure logic over ports (`ReportSource`, `ApprovalStore`, `EventSink`, `Clock`); `asyncio` per bot in the engine.

## Money impact
| What can go wrong | Worst case | Prevention |
|---|---|---|
| LLM report pushes size up | Oversized position | Verdict factor ≤ 1 by construction; the risk engine applies it and caps independently |
| Prompt-injected report | A trade you wouldn't take | Report can only confirm/downsize/veto; sizing and limits stay in code; L1 needs your click |
| Two pending approvals exceed a limit | Over-exposure | Reservations are held while pending; the gate is serialized |
| Approving an old proposal | Bad fill | Fresh price check against the band at approval time; expiry |
| Duplicate submit after a restart | Double position | Proposal → one client id (from the reservation); OMS idempotency; DB unique keys |
| Scheduler overlap | Double cycle | `max_instances=1`, `coalesce`; risk gate + OMS are idempotent anyway |
| Exit blocked by the queue | Larger loss | Exits/stops bypass approval at L1/L2 |

Property tests: random sequences of propose/approve/reject/expire/restart never leave a reservation open for a finished proposal, never release one twice, never submit an order for a non-approved proposal, and the verdict factor never exceeds 1.

## Risks & security
Approvals arrive via the API (Day 10, authenticated) or Telegram (weeks 3–4); the orchestrator only exposes `approve(id, by)` / `reject(id, by)`. No LLM tool can call them.

## Test plan
Fusion table tests; autonomy routing; approval queue (approve/reject/expire/stale/idempotent/restart); property tests above; scheduler registration with a fake scheduler (job ids, triggers, overlap settings); Redis sink against a fake client (and down-Redis behaviour); the end-to-end paper test.

## Docs to update
Orchestrator README, engine README (scheduler, `pnpm engine` run command), CHANGELOG, `.env.example` (autonomy defaults, Redis stream), progress note.

## Implementation notes (2026-12-05)
- Package `tradex_orchestrator` (fusion, autonomy, approvals, snapshot, cycle, testing); engine wiring in `orchestration_store`, `market_view`, `events`, `scheduler`, `runtime`, `engine_cli` (`pnpm engine`).
- Bars → proposal sizing uses `tradex_backtest.risk_sizer.market_info`, shared with the backtest sizer (same volatility/liquidity inputs).
- Prices: `AlpacaMarketData.latest_price` (latest trade); on failure the last stored close with its own timestamp, so the risk engine's freshness check decides. An instrument the store doesn't know is treated as no data (no trade).
- Unknown stored verdicts map to "no report" (downsize). Autonomy 3 in the DB runs as L2 (L3 is out of scope).
- The research nightly job runs the `research-nightly` command in-process (the sidecar, ADR 0003).
- Known limits: the equities cron does not know market holidays; sweep high-water marks are not persisted; approve/reject has no caller until the API (Day 10).

## Out of scope
L3 (allocation changes), per-trade live LLM overlay call, Telegram approvals (weeks 3–4), the API endpoints (Day 10), dashboard (Days 11–12).
