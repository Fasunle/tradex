# 007 — Research engine end to end

Status: implemented 2026-12-05 (offline; live runs need Anthropic auth and Alpaca news keys) · Owner: Claude · Date: 2026-12-05 · Money path: no

## Goal
Day 7 of doc 06: the nightly research pipeline of doc 05 §1, report storage, the scorecard (doc 05 §4) and on-demand research.

## Acceptance criteria
- [x] **Screen:** composite factor scores over all stored instruments (benchmark excluded); shortlist of 20 (10 in risk-off).
- [x] **News tagging** with Claude Haiku 5.5 (doc 07 D6) through the Batches API: one request per article, structured tags (sentiment, relevance, event type, catalyst, one-line summary), articles fenced as untrusted data; worst case reserved against the shared budget at submit, actual cost (50% batch price) recorded at collect; unfinished batches and budget refusals don't stop the run.
- [x] **Deep dives** on the top N (default 5) by composite + news, skipping assets with a report from today (cache per asset per day); stops at the first budget refusal.
- [x] **Ranked watchlist:** composite + 10 × news score + 20 × verdict sign × conviction/5; `avoid` listed separately, never ranked.
- [x] **Storage:** `research_reports` table (migration 0004): symbol, time, model, verdict, conviction, horizon, entry reference price, cost, unverified-source count, full report JSON.
- [x] **Scorecard:** forward 5/20/60-bar return and excess over the benchmark for each report; hit rate (bullish beat the benchmark, bearish/avoid lagged it; neutral has no hit) and average excess by verdict × conviction.
- [x] On-demand: `pnpm research SYMBOL` stores its report. (HTTP endpoint on Day 10.)
- [ ] Evaluate 20 real reports by hand and tune the prompts: needs Anthropic auth (first thing after `ant auth login`).

## Design
`tradex_research.tagging`, `.pipeline`, `.scorecard` are pure (ports: `BatchesApi`, `NewsFeed`, `ReportStore`). The engine provides `DbReportStore` (over `tradex_db.SqlResearchStore`), `SourceNewsFeed` (Alpaca news) and the CLI. Deep dives and tagging share one `SpendBudget`.

## Out of scope
Scheduling (APScheduler, Day 9), the orchestrator's use of reports (Day 9: reports older than 3 trading days are ignored), API endpoints (Day 10), automatic invalidation checks (invalidation is free text for now).
