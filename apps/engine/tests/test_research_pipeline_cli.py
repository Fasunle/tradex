import io
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy.engine import Engine

from tradex_core.clock import FixedClock
from tradex_data.adapters.alpaca import NewsItem
from tradex_db.research_store import SqlResearchStore
from tradex_db.snapshot_store import SqlSnapshotStore
from tradex_engine.cli import main
from tradex_engine.research_cli import ResearchDeps
from tradex_engine.research_job import Sources
from tradex_engine.research_pipeline_job import (
    SCORECARD_KEY,
    DbReportStore,
    SourceNewsFeed,
    format_nightly,
)
from tradex_research.agent import Outcome, ResearchResult
from tradex_research.pipeline import NightlyResult, WatchlistEntry
from tradex_research.pricing import TokenUsage
from tradex_research.report import ResearchReport
from tradex_research.tagging import NewsSignal
from tradex_research.testing import (
    ScriptedBatches,
    ScriptedMessages,
    draft,
    message,
    report_text,
    tag_reply,
)

NOW = datetime(2025, 5, 20, 22, tzinfo=UTC)  # fixture bars: 2024-01-01 .. 2025-05-14
EARLY = datetime(2024, 6, 1, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRADEX_RESEARCH_SPEND_LOG", str(tmp_path / "spend.jsonl"))


class _News:
    def fetch_news(self, symbols: list[str], start: datetime, end: datetime) -> list[NewsItem]:
        return [
            NewsItem("1", "ETH upgrade", "s", "src", "https://n/1", ("ETH/USD", "XYZ"), end),
            NewsItem("2", "both", "s", "src", "https://n/2", ("SOL/USD", "ETH/USD"), end),
        ]


def _run(engine: Engine, argv: list[str], deps: ResearchDeps) -> tuple[int, str]:
    out = io.StringIO()
    code = main(argv, engine_factory=lambda: engine, out=out, clock=FixedClock(NOW), research=deps)
    return code, out.getvalue()


def _report(symbol: str, at: datetime, **kw: object) -> ResearchReport:
    return ResearchReport(**draft(**kw), symbol=symbol, as_of=at, model="claude-opus-5-5")


def test_research_saves_the_report_with_the_last_close(engine: Engine) -> None:
    api = ScriptedMessages([message([report_text()])])
    code, _ = _run(engine, ["research", "SOL/USD", "--no-web"], ResearchDeps(api, None, Sources()))
    assert code == 0
    saved = SqlResearchStore(engine).latest("SOL/USD", NOW - timedelta(days=1))
    assert saved is not None
    assert saved.entry_price is not None
    assert saved.cost_usd > 0
    assert saved.payload["symbol"] == "SOL/USD"


def test_nightly_with_news_tagging_and_a_cached_report(engine: Engine) -> None:
    DbReportStore(SqlResearchStore(engine)).save(
        ResearchResult(
            "ETH/USD",
            Outcome.OK,
            _report("ETH/USD", NOW, verdict="avoid"),
            TokenUsage(),
            Decimal("0.1"),
            1,
        ),
        Decimal(100),
    )
    api = ScriptedMessages([message([report_text(verdict="bearish")])])
    batches = ScriptedBatches(replies={"news-0": tag_reply(), "news-1": tag_reply("negative")})
    deps = ResearchDeps(api, batches, Sources(news=_News()))
    code, text = _run(
        engine,
        ["research-nightly", "--benchmark", "BTC/USD", "--deep-dives", "1", "--shortlist", "4"],
        deps,
    )
    assert code == 0, text
    assert "# Research watchlist 2025-05-20" in text
    assert "news tagged" in text
    assert "Avoid: ETH/USD" in text  # cached report from today, no new dive
    assert "BTC/USD" not in text.split("|---|")[-1]  # benchmark isn't screened
    assert len(api.calls) == 1
    assert len(batches.submitted[0]) == 3  # ETH x2, SOL x1


def test_nightly_without_news(engine: Engine) -> None:
    api = ScriptedMessages([message([], "refusal")])
    code, text = _run(
        engine, ["research-nightly", "--no-news", "--deep-dives", "1"], ResearchDeps(api)
    )
    assert code == 0
    assert "Deep dives without a report:" in text
    assert "refused" in text
    assert "news tagging off" in text
    assert SqlSnapshotStore(engine).get(SCORECARD_KEY) is not None  # refreshed nightly


def test_scorecard_from_stored_reports(engine: Engine, tmp_path: Path) -> None:
    store = DbReportStore(SqlResearchStore(engine))
    for symbol, verdict in [("ETH/USD", "bullish"), ("SOL/USD", "bearish")]:
        store.save(
            ResearchResult(
                symbol,
                Outcome.OK,
                _report(symbol, EARLY, verdict=verdict),
                TokenUsage(),
                Decimal("0.2"),
                1,
            ),
            Decimal(100),
        )
    out = tmp_path / "sc.md"
    code, text = _run(
        engine,
        ["scorecard", "--benchmark", "BTC/USD", "--days", "400", "--out", str(out)],
        ResearchDeps(),
    )
    assert code == 0
    assert "2 reports" in text
    assert "| bullish | 3 | 1 |" in text
    assert "vs BTC/USD" in text
    assert out.read_text(encoding="utf-8") == text
    # the API serves the last scorecard from a snapshot (it can't import research, spec 010)
    snap = SqlSnapshotStore(engine).get(SCORECARD_KEY)
    assert snap is not None
    assert snap.payload["reports"] == 2
    assert snap.payload["benchmark"] == "BTC/USD"
    assert snap.payload["horizons"] == [5, 20, 60]
    bullish = next(r for r in snap.payload["rows"] if r["verdict"] == "bullish")
    assert bullish["conviction"] == 3
    assert set(bullish["hit_rate"]) == {"5", "20", "60"}
    code, text = _run(engine, ["scorecard", "--days", "1"], ResearchDeps())
    assert "No scored reports yet" in text
    assert "absolute" in text
    snap = SqlSnapshotStore(engine).get(SCORECARD_KEY)
    assert snap is not None
    assert snap.payload == {"reports": 0, "benchmark": None, "horizons": [5, 20, 60], "rows": []}


def test_news_feed_maps_items_to_requested_symbols() -> None:
    feed = SourceNewsFeed(_News(), FixedClock(NOW))
    arts = feed.articles(["ETH/USD", "SOL/USD"], NOW - timedelta(days=1))
    assert [(a.id, a.symbol) for a in arts] == [
        ("1:ETH/USD", "ETH/USD"),
        ("2:ETH/USD", "ETH/USD"),
        ("2:SOL/USD", "SOL/USD"),
    ]


def test_store_ignores_results_without_a_report(engine: Engine) -> None:
    store = DbReportStore(SqlResearchStore(engine))
    store.save(ResearchResult("X", Outcome.REFUSED, None, TokenUsage(), Decimal(0), 1), None)
    assert store.latest_report("X", NOW - timedelta(days=9)) is None


def test_format_nightly_escapes_pipes_and_shows_news() -> None:
    entry = WatchlistEntry(
        "AAA", 80.0, NewsSignal(0.5, 2, 1, 0), _report("AAA", NOW, thesis="a | b"), 90.0
    )
    text = format_nightly(NightlyResult(NOW, True, ("AAA",), (entry,), (), (), 2))
    assert "risk-off" in text
    assert "a / b" in text
    assert "+0.50 (2)" in text
