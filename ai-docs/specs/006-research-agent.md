# 006 — Research agent (Claude)

Status: implemented 2026-12-05 (offline; first live run needs Anthropic auth) · Owner: Claude · Date: 2026-12-05 · Money path: no (no orders, no balances: the agent's output can only reduce a position, Day 9)

## Goal
Day 6 of doc 06. The Claude deep dive from doc 05 §3: for one asset, gather evidence with read-only tools, build bull and bear cases, and return a schema-validated, cited `ResearchReport`, within a hard spend cap and safe against prompt injection (doc 08).

## Acceptance criteria
- [x] Tools: `get_quant_profile`, `get_price_history`, `get_news`, `get_filings`, `get_earnings_calendar`, plus Anthropic web search/fetch. Strict input schemas, inputs validated again in code.
- [x] **No order, account or key tools.** The allowlist is the complete set; a test fails if a trade-like tool appears; unknown tool names return an error; import-linter forbids `tradex_research` from importing risk, capital, backtest, data, db or the apps, and the money paths from importing research.
- [x] System prompt: bull/bear process, cite every claim, "unknown" over guessing, no price predictions, injection rules. Byte-stable so it stays cached.
- [x] Untrusted data: every tool result is fenced in `<untrusted_data>` tags; fake closing tags inside are neutralised; results over 20k characters are cut.
- [x] `ResearchReport` (doc 05 §3 + bull/bear cases) through structured outputs; pydantic validates the constraints the API schema can't express; the model can't set the symbol, time or model name. One repair turn on invalid output, then fail.
- [x] Citation check: cited URLs that never appeared in a tool result, web result or citation are reported as unverified.
- [x] Refusal → no report; `max_tokens` → no report (a truncated tool call is never run); `pause_turn` → sent back unchanged, container id kept; turn limit.
- [x] Retries: SDK default (2 retries on 429/5xx/connection); an API error ends the dive cleanly.
- [x] Cost and token logging per request (input, cache read/write, output, web searches) into an append-only JSONL spend ledger; costs in `Decimal`, rounded up; unknown model → refused.
- [x] **Spend cap** (D7): $150/month enforced as a daily cap (monthly / days in month) and as a monthly total. Each request reserves its worst-case cost (no cache, full `max_tokens`, max web searches) before it is sent; reservations are serialized; no room → the request isn't sent. Per-report cap $1.50.
- [x] Prompt caching: explicit breakpoint on the system prompt (caches tools + system) plus automatic caching for the growing conversation.
- [x] Engine wiring: `StoreResearchData` (stored bars, cross-sectional factor ranks, levels, regime; Alpaca news and EDGAR filings when configured; no earnings calendar source yet → "unavailable"); `pnpm research SYMBOL [--benchmark] [--no-web] [--out]`.

## Design
```
tradex_core ← tradex_research (report, prompts, tools, pricing, budget, agent)
tradex_engine → tradex_research + data/db/quant (StoreResearchData, research CLI)
```
Self-hosted loop (ADR 0003). `MessagesApi` port: `AnthropicMessages` (streams, returns the final message) in production, `ScriptedMessages` in tests. The Anthropic key is never read by Tradex: the SDK takes `ANTHROPIC_API_KEY` or an `ant auth login` session.

## Test plan
Scripted conversations for every stop reason, repair, injected tool calls, pause/resume with containers, unverified sources, budget exhaustion (daily, monthly, per report, concurrent reservations), API errors, schema/model parity and supported-keyword checks, tool fencing and validation, engine adapter against the SQLite fixture, CLI end to end with a fake API.

## Out of scope
Nightly pipeline, Batches news tagging (Haiku, D6), scorecard, report storage and the on-demand endpoint (Day 7). Mapping verdict/conviction to the bounded LLM factor (Day 9). Earnings calendar data source.

## Open items
- ADR 0003 changes the D5 default (Managed Agents → self-hosted). Your OK needed.
- Live check once auth exists: one real deep dive to confirm structured outputs together with web search/fetch, and to measure cost per report.
