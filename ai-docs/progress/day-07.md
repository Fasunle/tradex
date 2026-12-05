# Day 7 — Research engine end to end (2026-12-05)

Spec: [007](../specs/007-research-pipeline.md) · Branch: `feat/day-07-research-pipeline` (stacked on Day 6)

## Done
- **News tagging** (`tradex_research.tagging`): Claude Haiku 5.5 through the Batches API (half price), structured tags, articles fenced as untrusted data, budget reserved at submit and settled at collect, polling with a limit (an unfinished batch can be collected later).
- **Nightly pipeline** (`tradex_research.pipeline`): screen → news tagging → top-N deep dives (per-day cache, stops at the budget) → ranked watchlist, `avoid` apart. News or budget problems become notes, never crashes.
- **Scorecard** (`tradex_research.scorecard`): forward 5/20/60-bar returns and excess vs benchmark; hit rate and average excess by verdict × conviction.
- **Storage:** `research_reports` table (migration 0004) + `SqlResearchStore`; `pnpm research` stores its report with the last close as the entry reference.
- CLI: `pnpm research:nightly`, `pnpm scorecard`; research subcommands moved to `research_cli.py` so `cli.py` stays thin.

## Results
- Python: **597 tests**, coverage **99.93%**, research / db 100%; integration 6/6 (migrations match the models); ruff, mypy (151 files), import-linter 11 contracts; TS 24/24.
- Not run live (no Anthropic auth, no Alpaca keys). The "evaluate 20 reports by hand" step moves to the first session with auth.

## Refactor step
- `research_job` split into `build_data` / `build_budget` / `build_agent` so one budget is shared by tagging and deep dives.
- Research commands moved out of `cli.py` into `research_cli.py` behind one `ResearchDeps` injection point (replaces two ad-hoc test parameters).
- Deterministic tie-break (score, then symbol) for deep-dive priority.

## Next
Day 8: execution & OMS. **Money path: spec 008 first, then your approval before any code.**
