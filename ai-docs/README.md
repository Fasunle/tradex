# Tradex: AI Research & Trading Bot — Design Docs

Status: **APPROVED 2026-12-05, build in progress** · Created 2026-12-05 · Target: 2-week build

All research, architecture, and plans for Tradex live in this folder. Read them in order:

| # | Doc | What it answers |
|---|-----|-----------------|
| 01 | [Research findings](01-research-findings.md) | What actually works in AI trading, what doesn't, and what that means for our design |
| 02 | [Architecture](02-architecture.md) | System components, data flow, decision pipeline, autonomy levels |
| 03 | [Tech stack & monorepo](03-tech-stack-and-monorepo.md) | Languages, frameworks, brokers, data vendors, repo layout |
| 04 | [Goals, risk & guardrails](04-goals-risk-and-guardrails.md) | How your goals and risk level become hard limits the bot cannot break |
| 05 | [Asset research engine](05-asset-research-engine.md) | The feature that finds the assets most likely to do well |
| 06 | [Implementation plan](06-implementation-plan.md) | Day-by-day 2-week plan, milestones, and acceptance criteria |
| 07 | [Decisions needed](07-decisions-needed.md) | Questions to answer before we start coding |
| 08 | [Security](08-security.md) | Threats, controls, where each control gets built, and the pre-live checklist |
| 09 | [Capital, funding & payouts](09-capital-funding-payouts.md) | Capital cap, profit vault, sweep rules, payouts, and the "Add funds" flow |
| 10 | [Development workflow](10-development-workflow.md) | SDLC steps, ≥ 80% coverage gate, testing strategy, documentation standards |

## The plan in one paragraph

Tradex is a **research-first, risk-first** trading system. A quantitative engine scores a universe of assets every day. A Claude-powered research agent does deep dives on the top candidates (news, filings, catalysts, risks) and writes a cited thesis for each one. A decision orchestrator combines the quant signals and the research into trade proposals. A **deterministic risk engine** derived from your goals and risk level has the final say: it sizes every position and can veto any trade. The LLM never sends orders directly. Every trade starts in **paper trading**, and the system has to pass objective promotion gates before it touches real money. Everything is logged, explained, and visible on a web dashboard where you set goals, approve trades (or let it run within limits), and press a kill switch.

## Honest expectations

No architecture can guarantee profit. Published 2025–2026 studies of LLM trading agents (see doc 01) find that most do **not** beat simple baselines once you test them fairly. What we *can* build in two weeks is a system that:

1. only takes trades that a measurable, backtested edge supports,
2. keeps losses inside the limits you set,
3. measures itself honestly, so you know whether it is working before you scale up.

That is how you grow a portfolio "with confidence". The confidence comes from evidence and risk control, not from the AI.

> Not financial advice. Tradex is a personal tool. Managing other people's money with it would need licensing in most jurisdictions.
