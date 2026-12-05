"""The nightly research pipeline (doc 05 §1): screen → news tagging → deep dives → watchlist.

Pure orchestration over ports, so it runs the same from the scheduler, the CLI and tests:
- **Screen:** top composite scores (the quant screen is computed by the engine); risk-off shrinks
  the shortlist.
- **News:** articles for the shortlist, tagged in one batch (optional: no news source, no tags).
- **Deep dives:** the best few by composite + news, skipping assets that already have a report
  from today (reports are cached per asset per day). Stops at the first budget refusal.
- **Watchlist:** ranked by composite, news and the report's verdict/conviction. ``avoid`` is
  listed separately and never ranked.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Protocol

from tradex_core.clock import Clock
from tradex_research.agent import Outcome, ResearchAgent, ResearchResult
from tradex_research.budget import BudgetExceededError
from tradex_research.report import ResearchReport, Verdict
from tradex_research.tagging import (
    BatchNotReadyError,
    NewsArticle,
    NewsSignal,
    NewsTagger,
    news_signals,
)

_VERDICT_SIGN = {Verdict.BULLISH: 1.0, Verdict.NEUTRAL: 0.0, Verdict.BEARISH: -1.0}
NEWS_WEIGHT = 10.0  # composite points per unit of news score (-1..1)
VERDICT_WEIGHT = 20.0  # composite points for a conviction-5 bullish/bearish verdict


class ReportStore(Protocol):
    def latest_report(self, symbol: str, since: datetime) -> ResearchReport | None: ...

    def save(self, result: ResearchResult, entry_price: Decimal | None) -> None: ...


class NewsFeed(Protocol):
    def articles(self, symbols: Sequence[str], since: datetime) -> list[NewsArticle]: ...


@dataclass(frozen=True, slots=True)
class PipelineConfig:
    shortlist_size: int = 20
    risk_off_shortlist_size: int = 10
    deep_dives: int = 5
    news_days: int = 3

    def __post_init__(self) -> None:
        sizes = (self.shortlist_size, self.risk_off_shortlist_size, self.news_days)
        if min(sizes) < 1 or self.deep_dives < 0:
            raise ValueError("sizes must be >= 1 and deep_dives >= 0")


@dataclass(frozen=True, slots=True)
class WatchlistEntry:
    symbol: str
    composite: float
    news: NewsSignal | None
    report: ResearchReport | None
    rank_score: float


@dataclass(frozen=True, slots=True)
class NightlyResult:
    as_of: datetime
    risk_off: bool
    shortlist: tuple[str, ...]
    watchlist: tuple[WatchlistEntry, ...]
    avoid: tuple[WatchlistEntry, ...]
    dives: tuple[ResearchResult, ...]
    tagged: int
    notes: tuple[str, ...] = ()

    @property
    def cost_usd(self) -> Decimal:
        return sum((d.cost_usd for d in self.dives), Decimal(0))


def shortlist(scores: Mapping[str, float], size: int) -> list[str]:
    """Highest composite first; ties by symbol so the order is deterministic."""
    return [s for s, _ in sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))[:size]]


def rank_score(composite: float, news: NewsSignal | None, report: ResearchReport | None) -> float:
    score = composite
    if news is not None:
        score += NEWS_WEIGHT * news.score
    if report is not None and report.verdict in _VERDICT_SIGN:
        score += VERDICT_WEIGHT * _VERDICT_SIGN[report.verdict] * report.conviction / 5
    return score


@dataclass
class NightlyPipeline:
    agent: ResearchAgent
    store: ReportStore
    clock: Clock
    config: PipelineConfig = field(default_factory=PipelineConfig)
    tagger: NewsTagger | None = None
    feed: NewsFeed | None = None

    def run(
        self,
        scores: Mapping[str, float],
        prices: Mapping[str, Decimal],
        *,
        risk_off: bool = False,
    ) -> NightlyResult:
        now = self.clock.now().astimezone(UTC)
        cfg = self.config
        size = cfg.risk_off_shortlist_size if risk_off else cfg.shortlist_size
        names = shortlist(scores, size)
        notes: list[str] = []
        signals, tagged = self._news(names, now, notes)

        today = datetime(now.year, now.month, now.day, tzinfo=UTC)
        reports: dict[str, ResearchReport] = {}
        for symbol in names:
            cached = self.store.latest_report(symbol, today)
            if cached is not None:
                reports[symbol] = cached

        def priority(symbol: str) -> float:
            return rank_score(scores[symbol], signals.get(symbol), None)

        ordered = sorted(names, key=lambda s: (-priority(s), s))
        todo = [s for s in ordered if s not in reports]
        dives: list[ResearchResult] = []
        for symbol in todo[: cfg.deep_dives]:
            result = self.agent.research(symbol)
            dives.append(result)
            if result.report is not None:
                self.store.save(result, prices.get(symbol))
                reports[symbol] = result.report
            if result.outcome is Outcome.BUDGET:
                notes.append(f"stopped deep dives at {symbol}: {result.detail}")
                break

        entries = [
            WatchlistEntry(
                s,
                scores[s],
                signals.get(s),
                reports.get(s),
                rank_score(scores[s], signals.get(s), reports.get(s)),
            )
            for s in names
        ]
        avoid = tuple(e for e in entries if e.report and e.report.verdict is Verdict.AVOID)
        ranked = sorted(
            (e for e in entries if e not in avoid), key=lambda e: (-e.rank_score, e.symbol)
        )
        return NightlyResult(
            now, risk_off, tuple(names), tuple(ranked), avoid, tuple(dives), tagged, tuple(notes)
        )

    def _news(
        self, names: list[str], now: datetime, notes: list[str]
    ) -> tuple[dict[str, NewsSignal], int]:
        if self.tagger is None or self.feed is None:
            notes.append("news tagging off (no news source)")
            return {}, 0
        articles = self.feed.articles(names, now - timedelta(days=self.config.news_days))
        if not articles:
            notes.append("no news for the shortlist")
            return {}, 0
        try:
            result = self.tagger.tag(articles)
        except BudgetExceededError as exc:
            notes.append(f"news tagging skipped: {exc}")
            return {}, 0
        except BatchNotReadyError as exc:
            notes.append(f"news batch {exc.submitted.batch_id} still running; tags skipped")
            return {}, 0
        if result.failed:
            notes.append(f"{len(result.failed)} articles could not be tagged")
        return news_signals(articles, result.tags), len(result.tags)
