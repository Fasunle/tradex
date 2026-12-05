from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from tradex_core.clock import FixedClock
from tradex_research.agent import AgentConfig, ResearchAgent, ResearchResult
from tradex_research.budget import InMemorySpendLedger, SpendBudget
from tradex_research.pipeline import (
    NightlyPipeline,
    PipelineConfig,
    rank_score,
    shortlist,
)
from tradex_research.report import ResearchReport
from tradex_research.tagging import NewsArticle, NewsTagger
from tradex_research.testing import (
    ScriptedBatches,
    ScriptedMessages,
    StaticResearchData,
    draft,
    message,
    report_text,
    tag_reply,
)
from tradex_research.tools import ToolBox

NOW = datetime(2026, 12, 5, 23, tzinfo=UTC)
SCORES = {"AAA": 90.0, "BBB": 80.0, "CCC": 70.0, "DDD": 60.0}
PRICES = {s: Decimal(100) for s in SCORES}


@dataclass
class _Store:
    cached: dict[str, ResearchReport] = field(default_factory=dict)
    saved: list[tuple[str, Decimal | None]] = field(default_factory=list)

    def latest_report(self, symbol: str, since: datetime) -> ResearchReport | None:
        return self.cached.get(symbol)

    def save(self, result: ResearchResult, entry_price: Decimal | None) -> None:
        self.saved.append((result.symbol, entry_price))


@dataclass
class _Feed:
    items: list[NewsArticle]
    asked: list[tuple[tuple[str, ...], datetime]] = field(default_factory=list)

    def articles(self, symbols: Sequence[str], since: datetime) -> list[NewsArticle]:
        self.asked.append((tuple(symbols), since))
        return [a for a in self.items if a.symbol in symbols]


def _report(symbol: str, **kw: object) -> ResearchReport:
    return ResearchReport(**draft(**kw), symbol=symbol, as_of=NOW, model="m")


def _pipeline(
    replies: list[object],
    *,
    cap: Decimal = Decimal(150),
    config: PipelineConfig | None = None,
    tagger: NewsTagger | None = None,
    feed: _Feed | None = None,
    store: _Store | None = None,
) -> tuple[NightlyPipeline, ScriptedMessages, _Store]:
    api = ScriptedMessages(replies)  # type: ignore[arg-type]
    budget = SpendBudget(InMemorySpendLedger(), FixedClock(NOW), monthly_cap=cap)
    agent = ResearchAgent(
        api,
        ToolBox(StaticResearchData()),
        budget,
        FixedClock(NOW),
        AgentConfig(web_tools=False),
    )
    st = store or _Store()
    pipe = NightlyPipeline(
        agent, st, FixedClock(NOW), config or PipelineConfig(), tagger=tagger, feed=feed
    )
    return pipe, api, st


def test_shortlist_and_rank_score() -> None:
    assert shortlist({"B": 1.0, "A": 1.0, "C": 2.0}, 2) == ["C", "A"]
    bull = _report("X", verdict="bullish", conviction=5)
    assert rank_score(50, None, bull) == 70
    assert rank_score(50, None, _report("X", verdict="avoid")) == 50


def test_nightly_run_with_cache_dives_and_avoid() -> None:
    store = _Store(cached={"AAA": _report("AAA", verdict="bearish", conviction=5)})
    pipe, api, store = _pipeline(
        [
            message([report_text(verdict="avoid")]),  # BBB
            message([report_text(verdict="bullish", conviction=5)]),  # CCC
        ],
        config=PipelineConfig(shortlist_size=3, deep_dives=2),
        store=store,
    )
    result = pipe.run(SCORES, PRICES)
    assert result.shortlist == ("AAA", "BBB", "CCC")
    assert [d.symbol for d in result.dives] == ["BBB", "CCC"]
    assert store.saved == [("BBB", Decimal(100)), ("CCC", Decimal(100))]
    assert [e.symbol for e in result.watchlist] == ["CCC", "AAA"]  # 70+20 vs 90-20
    assert [e.symbol for e in result.avoid] == ["BBB"]
    assert result.cost_usd > 0
    assert "news tagging off" in result.notes[0]
    assert len(api.calls) == 2


def test_risk_off_shrinks_the_shortlist_and_budget_stops_the_dives() -> None:
    pipe, api, _ = _pipeline(
        [], cap=Decimal(1), config=PipelineConfig(risk_off_shortlist_size=2, deep_dives=5)
    )
    result = pipe.run(SCORES, PRICES, risk_off=True)
    assert result.shortlist == ("AAA", "BBB")
    assert len(result.dives) == 1
    assert "stopped deep dives at AAA" in result.notes[-1]
    assert api.calls == []


def test_news_tags_feed_the_priority_and_the_watchlist() -> None:
    arts = [
        NewsArticle("n1", "DDD", "h", "s", "src", "https://n/1", NOW),
        NewsArticle("n2", "AAA", "h", "s", "src", "https://n/2", NOW),
    ]
    batches = ScriptedBatches(
        replies={
            "news-0": tag_reply("positive"),
            "news-1": tag_reply("negative", event_type="legal"),
        }
    )
    budget = SpendBudget(InMemorySpendLedger(), FixedClock(NOW), monthly_cap=Decimal(150))
    tagger = NewsTagger(batches, budget, FixedClock(NOW), sleep=lambda _: None)
    feed = _Feed(arts)
    pipe, _, _ = _pipeline(
        [message([report_text(verdict="neutral")])],
        config=PipelineConfig(deep_dives=1),
        tagger=tagger,
        feed=feed,
    )
    result = pipe.run({**SCORES, "AAA": 85.0}, PRICES)
    assert result.tagged == 2
    assert feed.asked[0][1] == NOW - timedelta(days=3)
    assert result.dives[0].symbol == "BBB"  # bad news drops AAA from 85 to 75, below BBB
    news_a = next(e for e in result.watchlist if e.symbol == "AAA").news
    assert news_a is not None
    assert news_a.red_flags == 1


@pytest.mark.parametrize(
    ("batches", "cap", "note"),
    [
        (ScriptedBatches(replies={"news-0": None}), Decimal(150), "could not be tagged"),
        (ScriptedBatches(statuses=["in_progress"]), Decimal(150), "still running"),
        (ScriptedBatches(), Decimal(0), "news tagging skipped"),
    ],
)
def test_news_problems_never_stop_the_run(
    batches: ScriptedBatches, cap: Decimal, note: str
) -> None:
    budget = SpendBudget(InMemorySpendLedger(), FixedClock(NOW), monthly_cap=cap)
    tagger = NewsTagger(batches, budget, FixedClock(NOW), sleep=lambda _: None)
    feed = _Feed([NewsArticle("n1", "AAA", "h", "s", "src", "https://n/1", NOW)])
    pipe, _, _ = _pipeline([], config=PipelineConfig(deep_dives=0), tagger=tagger, feed=feed)
    result = pipe.run(SCORES, PRICES)
    assert any(note in n for n in result.notes)


def test_no_articles_and_config_validation() -> None:
    budget = SpendBudget(InMemorySpendLedger(), FixedClock(NOW), monthly_cap=Decimal(150))
    tagger = NewsTagger(ScriptedBatches(), budget, FixedClock(NOW))
    pipe, _, _ = _pipeline([], config=PipelineConfig(deep_dives=0), tagger=tagger, feed=_Feed([]))
    assert "no news" in pipe.run(SCORES, PRICES).notes[0]
    with pytest.raises(ValueError, match="sizes"):
        PipelineConfig(shortlist_size=0)
