# tradex-research

The Claude research agent (spec 006, ADR 0003). One deep dive = a short tool-use conversation on the Messages API that ends in a validated, cited `ResearchReport`.

| Module | What |
|---|---|
| `report` | `ReportDraft` (what the model writes), `ResearchReport` (stamped by Tradex), hand-written `REPORT_SCHEMA` for structured outputs |
| `prompts` | Byte-stable system prompt (bull/bear, citations, injection rules) and the user turns |
| `tools` | Read-only tool definitions, the `ResearchData` port, `ToolBox` (validation, `<untrusted_data>` fencing, URL collection). `ALLOWED_TOOLS` is the complete list: no order/account/key tools |
| `pricing` | `TokenUsage`, `ModelPrice`, `PRICES` (Decimal, rounded up; unknown model refused) |
| `budget` | `SpendBudget` (daily = monthly / days in month, plus the month total; reserve before every request), `JsonlSpendLedger`, `InMemorySpendLedger` |
| `agent` | `ResearchAgent` (the loop), `AgentConfig`, `ResearchResult`/`Outcome`, `MessagesApi` port and `AnthropicMessages` adapter |
| `tagging` | `NewsTagger` (Haiku 5.5 via the Batches API, structured tags, budget reserve/settle), `news_signals` (relevance-weighted sentiment per asset), `BatchesApi` port + `AnthropicBatches` |
| `pipeline` | `NightlyPipeline`: shortlist → news → deep dives (per-day cache, stops at the budget) → ranked watchlist |
| `scorecard` | Forward returns and excess vs benchmark per report; hit rate / average excess by verdict × conviction |
| `config` | `ResearchSettings` (`TRADEX_RESEARCH_*`) |
| `testing` | `ScriptedMessages`, message builders, `StaticResearchData` |

## Usage
```python
agent = ResearchAgent(AnthropicMessages(), ToolBox(data), budget, SystemClock())
result = agent.research("AAPL")
if result.ok:
    print(result.report.verdict, result.cost_usd, result.unverified_sources)
```
From the repo root: `pnpm research AAPL --benchmark SPY` (engine CLI; options in `apps/engine/README.md`).

## Auth
Tradex never reads the key. Sign in with `ant auth login` (or set `ANTHROPIC_API_KEY` in your shell / secret store). Use a separate key per environment with a spend limit in the Console as a second guard behind the in-code cap.

## Safety
- No trading tools; import-linter keeps this package away from risk, capital, execution, data, db and the apps.
- Tool output is untrusted data; instructions inside it are ignored by rule and can't reach a tool that doesn't exist.
- Every request reserves its worst-case cost first; when the cap is reached, requests stop (fail closed).
