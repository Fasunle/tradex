"""Nightly research and the scorecard (spec 007), wired to the database and data adapters."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from tradex_core.clock import Clock
from tradex_core.market import InstrumentRef, Timeframe
from tradex_db.bar_store import SqlBarStore
from tradex_db.research_store import SqlResearchStore
from tradex_engine.backtest_job import FAR_FUTURE, FAR_PAST
from tradex_engine.research_data import NewsSource
from tradex_research.agent import ResearchResult
from tradex_research.pipeline import NightlyResult
from tradex_research.report import ResearchReport
from tradex_research.scorecard import HORIZONS, ReportRef, ScorecardRow, score_reports, summarize
from tradex_research.tagging import NewsArticle


class DbReportStore:
    """``ReportStore`` over ``SqlResearchStore``: the full report goes in as JSON."""

    def __init__(self, store: SqlResearchStore) -> None:
        self._store = store

    def latest_report(self, symbol: str, since: datetime) -> ResearchReport | None:
        row = self._store.latest(symbol, since)
        return None if row is None else ResearchReport.model_validate(row.payload)

    def save(self, result: ResearchResult, entry_price: Decimal | None) -> None:
        report = result.report
        if report is None:
            return
        self._store.add(
            symbol=report.symbol,
            as_of=report.as_of,
            model=report.model,
            verdict=report.verdict.value,
            conviction=report.conviction,
            horizon_days=report.horizon_days,
            entry_price=entry_price,
            cost_usd=result.cost_usd,
            unverified_sources=len(result.unverified_sources),
            payload=report.model_dump(mode="json"),
        )


class SourceNewsFeed:
    """``NewsFeed`` over Alpaca news: one article per (item, requested symbol it mentions)."""

    def __init__(self, source: NewsSource, clock: Clock) -> None:
        self._source = source
        self._clock = clock

    def articles(self, symbols: Sequence[str], since: datetime) -> list[NewsArticle]:
        wanted = set(symbols)
        out = []
        for item in self._source.fetch_news(list(symbols), since, self._clock.now()):
            for symbol in sorted(wanted.intersection(item.symbols)):
                out.append(
                    NewsArticle(
                        f"{item.id}:{symbol}",
                        symbol,
                        item.headline,
                        item.summary,
                        item.source,
                        item.url,
                        item.created_at,
                    )
                )
        return out


def format_nightly(result: NightlyResult) -> str:
    lines = [
        f"# Research watchlist {result.as_of:%Y-%m-%d}",
        "",
        f"Regime: {'risk-off' if result.risk_off else 'risk-on'} · shortlist "
        f"{len(result.shortlist)} · news tagged {result.tagged} · deep dives "
        f"{len(result.dives)} (${result.cost_usd:.4f})",
        "",
        "| # | symbol | rank | composite | news | verdict | conviction | thesis |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for i, e in enumerate(result.watchlist, 1):
        news = f"{e.news.score:+.2f} ({e.news.articles})" if e.news else "-"
        verdict = e.report.verdict.value if e.report else "-"
        conviction = str(e.report.conviction) if e.report else "-"
        thesis = e.report.thesis.replace("|", "/") if e.report else ""
        lines.append(
            f"| {i} | {e.symbol} | {e.rank_score:.1f} | {e.composite:.1f} | {news} | {verdict} "
            f"| {conviction} | {thesis} |"
        )
    if result.avoid:
        lines += ["", "Avoid: " + ", ".join(e.symbol for e in result.avoid)]
    failed = [d for d in result.dives if not d.ok]
    if failed:
        lines += ["", "Deep dives without a report:"]
        lines += [f"- {d.symbol}: {d.outcome.value} {d.detail}".rstrip() for d in failed]
    if result.notes:
        lines += ["", "Notes:"] + [f"- {n}" for n in result.notes]
    return "\n".join(lines) + "\n"


def _closes(store: SqlBarStore, ref: InstrumentRef) -> list[tuple[datetime, Decimal]]:
    return [(b.ts, b.close) for b in store.read_bars(ref, Timeframe.D1, FAR_PAST, FAR_FUTURE)]


def run_scorecard(
    bars: SqlBarStore,
    reports: SqlResearchStore,
    *,
    now: datetime,
    days: int,
    benchmark: InstrumentRef | None,
) -> tuple[list[ScorecardRow], int]:
    rows = [r for r in reports.between(now - timedelta(days=days), now) if r.entry_price]
    refs = {r.symbol: r for r in bars.list_instruments()}
    closes = {s: _closes(bars, refs[s]) for s in {r.symbol for r in rows} if s in refs}
    bench = _closes(bars, benchmark) if benchmark is not None else None
    report_refs = [
        ReportRef(r.symbol, r.as_of, r.verdict, r.conviction, r.entry_price)
        for r in rows
        if r.entry_price is not None
    ]
    return summarize(score_reports(report_refs, closes, bench)), len(report_refs)


SCORECARD_KEY = "scorecard"  # engine snapshot the API serves at GET /research/scorecard
SCORECARD_DAYS = 180


def scorecard_payload(
    rows: list[ScorecardRow], n_reports: int, benchmark: str | None
) -> dict[str, Any]:
    """The scorecard as JSON for the API (horizon keys become strings in JSON)."""
    return {
        "reports": n_reports,
        "benchmark": benchmark,
        "horizons": list(HORIZONS),
        "rows": [
            {
                "verdict": r.verdict,
                "conviction": r.conviction,
                "reports": r.reports,
                "hit_rate": {str(h): r.hit_rate[h] for h in HORIZONS},
                "avg_excess": {str(h): r.avg_excess[h] for h in HORIZONS},
                "scored": {str(h): r.scored[h] for h in HORIZONS},
            }
            for r in rows
        ],
    }


def _pct(value: float | None, *, signed: bool = True) -> str:
    if value is None:
        return "-"
    return f"{value:+.1%}" if signed else f"{value:.0%}"


def format_scorecard(rows: list[ScorecardRow], n_reports: int, benchmark: str | None) -> str:
    vs = f"vs {benchmark}" if benchmark else "absolute (no benchmark)"
    head = " | ".join(f"hit {h}d | excess {h}d" for h in HORIZONS)
    lines = [
        "# Research scorecard",
        "",
        f"{n_reports} reports · excess return {vs} · hit = bullish beat it, bearish/avoid lagged",
        "",
        f"| verdict | conviction | reports | {head} |",
        "|---|---|---|" + "---|---|" * len(HORIZONS),
    ]
    for r in rows:
        cells = " | ".join(
            f"{_pct(r.hit_rate[h], signed=False)} | {_pct(r.avg_excess[h])}" for h in HORIZONS
        )
        lines.append(f"| {r.verdict} | {r.conviction} | {r.reports} | {cells} |")
    if not rows:
        lines.append("\nNo scored reports yet: horizons need 5/20/60 trading days after a report.")
    return "\n".join(lines) + "\n"
