# tradex-orchestrator

The decision loop (spec 009): strategy signals + the latest stored research → risk proposals → the serialized risk gate → (L1) your approval queue or (L2) the OMS. **Money path:** ≥ 95% coverage, ≥ 85% mutation score, Decimal only, mypy strict. Imports core, quant, risk and execution only. It never imports the research (LLM) package or the database: the engine maps stored reports onto `ReportView` and provides the stores.

| Module | What |
|---|---|
| `fusion` | `verdict_for(report)` (confirm / downsize / veto, table below), `fuse(signal, …)` → risk `Proposal` or `Skip`, `research_exit` (a held symbol turned bearish/avoid), `regime_multiplier` |
| `autonomy` | `Autonomy` L0 (log only), L1 (approval queue, default), L2 (auto within limits) |
| `approvals` | `ApprovalQueue`: pending proposals hold their risk reservation; approve (fresh price, band check → `stale`), reject, expire (4 h equities, 1 h crypto), `expire_all("restart")` |
| `snapshot` | Builds the risk `Portfolio` from our own orders + broker cash, with peak/day/week equity marks |
| `cycle` | `TradingCycle.run(bot)`: context → strategy → fusion → `evaluate_and_reserve` → route by autonomy; exits bypass approval |
| `testing` | `PaperWorld` (real RiskGate + SimulatedBroker + OMS + queue + cycle), scripted strategies and reports |

## Research verdicts (the LLM can only reduce size)

| Latest report (fresh) | Verdict | Size factor |
|---|---|---|
| bullish, conviction ≥ 3, no red flags | confirm | 1.0 |
| bullish with conviction < 3 or any red flag, or neutral | downsize | 0.5 |
| bearish or avoid | veto | 0 (no proposal reaches the gate) |
| none, stale (older than its horizon or 7 days), from the future, unparseable | downsize | 0.5 |

Exits are never vetoed or downsized. An entry without a stop hint is dropped (`no_stop`).

## Safety notes
- Risk reservations live in memory. On start-up, still-pending approvals are expired with the reason `restart`; the next cycle re-proposes them. There is never an order without a live reservation.
- Approving twice, or approving an expired/rejected item, does nothing.
- One proposal → one client order id (derived from the reservation), so a retry after a crash can't double the position (OMS idempotency + unique DB keys).
