"""``tradex-engine research SYMBOL``: one Claude deep dive over Tradex's own data (spec 006)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from tradex_core.clock import Clock
from tradex_core.market import InstrumentRef, Timeframe
from tradex_data.adapters.alpaca import AlpacaMarketData
from tradex_data.adapters.edgar import EdgarClient
from tradex_data.config import DataSettings
from tradex_db.bar_store import SqlBarStore
from tradex_engine.backtest_job import load_series
from tradex_engine.research_data import FilingSource, NewsSource, StoreResearchData
from tradex_research.agent import AgentConfig, MessagesApi, ResearchAgent, ResearchResult
from tradex_research.budget import JsonlSpendLedger, SpendBudget
from tradex_research.config import ResearchSettings
from tradex_research.tools import ToolBox


@dataclass(frozen=True, slots=True)
class Sources:
    news: NewsSource | None = None
    filings: FilingSource | None = None


def default_sources(settings: DataSettings) -> Sources:
    """News needs Alpaca keys and filings an SEC User-Agent; each is skipped when missing."""
    news = None
    if settings.alpaca_api_key_id is not None and settings.alpaca_api_secret_key is not None:
        news = AlpacaMarketData.from_settings(settings)
    filings = EdgarClient.from_settings(settings) if settings.sec_user_agent is not None else None
    return Sources(news, filings)


def build_data(
    store: SqlBarStore,
    refs: Sequence[InstrumentRef],
    *,
    clock: Clock,
    sources: Sources,
    benchmark: InstrumentRef | None = None,
) -> StoreResearchData:
    series = load_series(store, refs, Timeframe.D1)
    return StoreResearchData(
        series, clock, benchmark=benchmark, news=sources.news, filings=sources.filings
    )


def build_budget(settings: ResearchSettings, clock: Clock) -> SpendBudget:
    """One budget per process, shared by deep dives and news tagging."""
    return SpendBudget(
        JsonlSpendLedger(settings.research_spend_log),
        clock,
        monthly_cap=settings.research_monthly_budget_usd,
    )


def build_agent(
    data: StoreResearchData,
    *,
    api: MessagesApi,
    clock: Clock,
    settings: ResearchSettings,
    budget: SpendBudget,
) -> ResearchAgent:
    config = AgentConfig(
        model=settings.research_model,
        effort=settings.research_effort,
        max_report_cost=settings.research_max_report_cost_usd,
        web_tools=settings.research_web_tools,
    )
    return ResearchAgent(api, ToolBox(data), budget, clock, config)


def format_research(result: ResearchResult) -> str:
    head = (
        f"# Research: {result.symbol}\n\n"
        f"Outcome: {result.outcome.value} · turns {result.turns} · "
        f"cost ${result.cost_usd:.4f} · tokens in {result.usage.total_input_tokens} "
        f"(cached {result.usage.cache_read_tokens}) / out {result.usage.output_tokens}\n"
    )
    r = result.report
    if r is None:
        return head + f"\nNo report: {result.detail}\n"
    lines = [
        head,
        f"**{r.verdict.value.upper()}** · conviction {r.conviction}/5 · horizon {r.horizon_days}d"
        f" · as of {r.as_of:%Y-%m-%d %H:%M} UTC · {r.model}\n",
        f"{r.thesis}\n",
        f"**Bull case:** {r.bull_case}\n",
        f"**Bear case:** {r.bear_case}\n",
        f"**Invalidation:** {r.invalidation}\n",
    ]
    if r.catalysts:
        lines.append("## Catalysts")
        lines += [f"- {c.date}: {c.event} ({c.impact.value})" for c in r.catalysts]
        lines.append("")
    if r.risks:
        lines.append("## Risks")
        lines += [f"- [{x.severity.value}] {x.risk}" for x in r.risks]
        lines.append("")
    if r.red_flags:
        lines.append("Red flags: " + ", ".join(r.red_flags) + "\n")
    lines.append("## Sources")
    lines += [f"- [{s.title}]({s.url}) ({s.published})" for s in r.sources]
    if result.unverified_sources:
        lines.append(
            "\n**Warning:** not retrieved in this session (possibly invented): "
            + ", ".join(result.unverified_sources)
        )
    lines.append(f"\nData quality: {r.data_quality_notes}\n")
    return "\n".join(lines)
