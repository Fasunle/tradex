# Day 6 — Research agent (Claude) (2026-12-05)

Spec: [006](../specs/006-research-agent.md) · ADR: [0003](../adr/0003-self-hosted-research-loop.md) (proposed) · Branch: `feat/day-06-research-agent` (stacked on Day 5)

## Done
- **`tradex-research`** (new): self-hosted tool-use loop on the Messages API with `claude-opus-5-5`, effort `medium`, streaming, structured outputs into a `ResearchReport` (doc 05 §3 + bull/bear cases). Tradex stamps the symbol, time and model; the model can't.
- Read-only tools (`get_quant_profile`, `get_price_history`, `get_news`, `get_filings`, `get_earnings_calendar`) plus web search/fetch. **No trading, account or key tools**, enforced by an allowlist test and two new import-linter contracts.
- Prompt-injection defences: `<untrusted_data>` fencing with tag neutralisation, size cut-off, system-prompt rules, unknown tools return errors, a citation check flags sources the model never retrieved.
- Stop reasons: refusal and `max_tokens` never produce a report; `pause_turn` resumes with the container id; one repair turn for invalid output; turn limit.
- **Spend cap:** $150/month → daily cap (monthly / days in month) + month total; worst-case cost reserved before every request under a lock; per-report cap $1.50; append-only `var/claude-spend.jsonl` with tokens (incl. cache reads/writes, web searches) and cost per request. Prices in `Decimal`, rounded up; unknown model refused.
- Prompt caching: breakpoint on the system prompt + automatic caching of the conversation.
- Engine: `StoreResearchData` (bars, cross-sectional factor ranks, 52-week range, SMAs, ATR, regime; Alpaca news / EDGAR filings when configured), `pnpm research SYMBOL [--benchmark] [--no-web] [--out]`.

## Results
- Python: **569 tests** (58 new), coverage **99.96%**, research package 100% line + branch (test helpers aside); gates OK; ruff, mypy strict (140 files), import-linter **11 contracts**; TS 24/24.
- Not run live: no Anthropic auth on this machine. First real run: `ant auth login` (or `ANTHROPIC_API_KEY`), then `pnpm research BTC/USD --benchmark BTC/USD`. That run will also confirm structured outputs together with web search/fetch (documented as compatible; `--no-web` is the fallback).
- Expected cost per deep dive: a few to ~25 cents at Opus 5.5 list prices, depending on turns and searches. The first live runs measure it. The $1.50 per-report cap and the ~$4.83/day cap (December) bound it either way.

## Refactor step
- Settings moved into `tradex_research.config` (the agent stays settings-free and testable); engine wiring in `research_job`, CLI stays thin.
- Factor scores in `StoreResearchData` computed once per run (cached), not per tool call; NaN indicators map to `null` instead of length guards.

## Decisions / notes
- **ADR 0003 (needs your OK):** self-hosted loop instead of the doc 07 D5 default (Managed Agents). Reasons: one spend ledger with per-request reservations, offline tests, data stays local. Reversible behind the `MessagesApi` port.
- No earnings-calendar source yet: the tool says "unavailable" and the model is told to write "unknown".
- Refusal fallbacks (server-side) aren't enabled: a refused dive yields no report, and the orchestrator then runs on quant alone (Day 9).

## Next
Day 7: nightly pipeline (screen → Haiku batch news tagging → top-N deep dives → ranked watchlist), report storage, scorecard, on-demand research.
