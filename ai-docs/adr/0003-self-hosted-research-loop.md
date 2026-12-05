# 0003 — Research agent: self-hosted Messages API loop, run as a sidecar

Status: accepted 2026-12-05 (your suggestion: a sidecar that starts in the same process and can be split out later) · Date: 2026-12-05

## Context
Doc 07 D5 defaulted to Claude Managed Agents for the research agent and named a self-hosted loop on the Messages API as the alternative. Building Day 6 showed what each option means here:
- The tools read Tradex's own database (quant profile, bars, news, filings). Under Managed Agents they would be custom tools answered by our process over the event stream anyway, so the data and most of the code stay with us either way.
- The spend cap (D7) has to hold across research, news tagging and on-demand requests. A self-hosted loop can reserve the worst-case cost before **every** request and log every request's usage in one ledger.
- Tests have to run offline (CLAUDE.md). A loop behind a one-method `MessagesApi` port is fully testable with scripted responses.
- No Anthropic credentials are available yet, so nothing could be provisioned (agents, environments) today.

## Decision
Run the research agent as a manual tool-use loop on the Messages API inside the engine (`tradex_research.ResearchAgent`), using `claude-opus-5-5`, structured outputs for the report, Anthropic's web search/fetch server tools, and prompt caching. The loop is behind the `MessagesApi` port, so a Managed Agents runner can be added later without touching tools, prompts, the report schema or the budget.

### Sidecar boundary
The research engine is a sidecar to the trading engine:
- **Now:** it runs in the engine's process (its own CLI commands and, from Day 9, its own scheduler jobs).
- **Contract:** it talks to the rest of Tradex only through the database: it reads bars/instruments and writes `research_reports`, and it keeps its own spend ledger. It never calls the orchestrator, risk, capital or execution code (import-linter forbids it), and the orchestrator reads reports only from `research_reports`.
- **Later:** moving it to its own process or container is a deployment change (a second entrypoint/compose service with the same image), not a code change. A crash or a slow Claude call then can't touch trading at all.

## Consequences
- One deployment, one spend ledger, offline tests, easy local debugging.
- We own the loop: `pause_turn`, refusals, truncation, retries (the SDK retries 429/5xx twice) and turn limits are our code and are tested.
- No hosted scheduler or session history: the nightly job runs on our APScheduler (Day 7/9), and reports are stored by us.
- Reversible: if you prefer Managed Agents (doc 07 D5 default), a second `MessagesApi`/runner implementation can be added; session budgets would then back up our own cap.
