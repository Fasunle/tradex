"""Research subcommands of ``tradex-engine``: ``research``, ``research-nightly``, ``scorecard``."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TextIO

from sqlalchemy import Engine

from tradex_core.clock import Clock
from tradex_core.market import InstrumentRef
from tradex_data.config import DataSettings
from tradex_db.bar_store import SqlBarStore
from tradex_db.research_store import SqlResearchStore
from tradex_db.snapshot_store import SqlSnapshotStore
from tradex_engine.research_job import (
    Sources,
    build_agent,
    build_budget,
    build_data,
    default_sources,
    format_research,
)
from tradex_engine.research_pipeline_job import (
    SCORECARD_DAYS,
    SCORECARD_KEY,
    DbReportStore,
    SourceNewsFeed,
    format_nightly,
    format_scorecard,
    run_scorecard,
    scorecard_payload,
)
from tradex_research.agent import AnthropicMessages, MessagesApi
from tradex_research.config import ResearchSettings
from tradex_research.pipeline import NightlyPipeline, PipelineConfig
from tradex_research.scorecard import ScorecardRow
from tradex_research.tagging import AnthropicBatches, BatchesApi, NewsTagger

COMMANDS = frozenset({"research", "research-nightly", "scorecard"})


@dataclass(frozen=True, slots=True)
class ResearchDeps:
    """Injected in tests; ``None`` means the real Anthropic client / configured data sources."""

    api: MessagesApi | None = None
    batches: BatchesApi | None = None
    sources: Sources | None = None


def add_commands(sub: Any) -> None:
    rs = sub.add_parser("research", help="Claude deep dive on one asset (needs Anthropic auth)")
    rs.add_argument("symbol")
    _common(rs)
    rs.add_argument("--no-web", action="store_true", help="no web search/fetch, our data only")
    nr = sub.add_parser("research-nightly", help="screen, tag news, deep dives, watchlist")
    _common(nr)
    nr.add_argument("--no-web", action="store_true")
    nr.add_argument("--shortlist", type=int, default=20)
    nr.add_argument("--deep-dives", type=int, default=5)
    nr.add_argument("--no-news", action="store_true", help="skip the news tagging batch")
    sc = sub.add_parser("scorecard", help="forward returns of past research reports")
    _common(sc)
    sc.add_argument("--days", type=int, default=180, help="reports from the last N days")


def _common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--benchmark", default=None, help="symbol for the regime / excess returns")
    p.add_argument("--out", type=Path, default=None, help="also write the markdown here")


def run(
    args: argparse.Namespace, engine: Engine, stream: TextIO, clock: Clock, deps: ResearchDeps
) -> int:
    bars = SqlBarStore(engine)
    stored = bars.list_instruments()
    name = (args.benchmark or "").upper()
    benchmark = next((r for r in stored if r.symbol == name), None)
    reports = SqlResearchStore(engine)
    if args.command == "scorecard":
        rows, n = _publish_scorecard(
            engine, bars, reports, clock, days=args.days, benchmark=benchmark
        )
        return _emit(
            args, stream, format_scorecard(rows, n, benchmark.symbol if benchmark else None), 0
        )

    settings = ResearchSettings()
    if args.no_web:
        settings = settings.model_copy(update={"research_web_tools": False})
    sources = deps.sources or default_sources(DataSettings())
    data = build_data(bars, stored, clock=clock, sources=sources, benchmark=benchmark)
    budget = build_budget(settings, clock)
    agent = build_agent(
        data, api=deps.api or AnthropicMessages(), clock=clock, settings=settings, budget=budget
    )
    store = DbReportStore(reports)
    if args.command == "research":
        symbol = args.symbol.upper()
        if not any(r.symbol == symbol for r in stored):
            stream.write(f"error: no stored bars for {symbol} (run backfill first)\n")
            return 2
        result = agent.research(symbol)
        store.save(result, data.last_prices().get(symbol))
        return _emit(args, stream, format_research(result), 0 if result.ok else 1)

    tagger = feed = None
    if not args.no_news and sources.news is not None:
        tagger = NewsTagger(deps.batches or AnthropicBatches(), budget, clock)
        feed = SourceNewsFeed(sources.news, clock)
    pipeline = NightlyPipeline(
        agent,
        store,
        clock,
        PipelineConfig(
            shortlist_size=args.shortlist,
            risk_off_shortlist_size=max(1, args.shortlist // 2),
            deep_dives=args.deep_dives,
        ),
        tagger=tagger,
        feed=feed,
    )
    nightly = pipeline.run(
        data.composites(exclude=benchmark), data.last_prices(), risk_off=data.risk_off()
    )
    _publish_scorecard(engine, bars, reports, clock, days=SCORECARD_DAYS, benchmark=benchmark)
    return _emit(args, stream, format_nightly(nightly), 0)


def _publish_scorecard(
    engine: Engine,
    bars: SqlBarStore,
    reports: SqlResearchStore,
    clock: Clock,
    *,
    days: int,
    benchmark: InstrumentRef | None,
) -> tuple[list[ScorecardRow], int]:
    """Score the reports and store the result as a snapshot for the dashboard."""
    now = clock.now()
    rows, n = run_scorecard(bars, reports, now=now, days=days, benchmark=benchmark)
    payload = scorecard_payload(rows, n, benchmark.symbol if benchmark else None)
    SqlSnapshotStore(engine).put(SCORECARD_KEY, payload, now)
    return rows, n


def _emit(args: argparse.Namespace, stream: TextIO, text: str, code: int) -> int:
    if args.out is not None:  # the file first: it keeps every character
        args.out.write_text(text, encoding="utf-8")
    stream.write(text)
    return code
