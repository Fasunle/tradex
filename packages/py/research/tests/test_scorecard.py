from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from tradex_research.scorecard import ReportRef, forward_return, score_reports, summarize

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def _closes(values: list[float]) -> list[tuple[datetime, Decimal]]:
    return [(T0 + timedelta(days=i), Decimal(str(v))) for i, v in enumerate(values)]


def test_forward_return_counts_bars_after_the_report() -> None:
    closes = _closes([100, 101, 102, 103, 104, 110])
    assert forward_return(closes, T0, Decimal(100), 1) == pytest.approx(0.01)
    assert forward_return(closes, T0, Decimal(100), 5) == pytest.approx(0.10)
    assert forward_return(closes, T0, Decimal(100), 6) is None  # not elapsed yet
    assert forward_return(closes, T0, Decimal(0), 1) is None


def test_scorecard_by_verdict_and_conviction() -> None:
    up = _closes([100, 102, 104, 106, 108, 110])
    down = _closes([100, 99, 98, 97, 96, 95])
    bench = _closes([100, 100, 101, 101, 101, 102])
    reports = [
        ReportRef("UP", T0, "bullish", 4, Decimal(100)),
        ReportRef("DOWN", T0, "bullish", 4, Decimal(100)),
        ReportRef("DOWN", T0, "bearish", 3, Decimal(100)),
        ReportRef("UP", T0, "neutral", 2, Decimal(100)),
        ReportRef("MISSING", T0, "bullish", 4, Decimal(100)),
    ]
    scored = score_reports(reports, {"UP": up, "DOWN": down}, bench, horizons=(5, 20))
    assert scored[0].excess[5] == pytest.approx(0.08)
    assert scored[0].returns[20] is None
    rows = {(r.verdict, r.conviction): r for r in summarize(scored, horizons=(5, 20))}
    bull = rows[("bullish", 4)]
    assert bull.reports == 3
    assert bull.scored[5] == 2
    assert bull.hit_rate[5] == 0.5
    assert bull.avg_excess[20] is None
    assert rows[("bearish", 3)].hit_rate[5] == 1.0
    assert rows[("neutral", 2)].hit_rate[5] is None
    assert rows[("neutral", 2)].avg_excess[5] == pytest.approx(0.08)


def test_without_benchmark_excess_is_the_raw_return_and_early_reports_have_none() -> None:
    up = _closes([100, 110])
    scored = score_reports(
        [ReportRef("UP", T0, "bullish", 1, Decimal(100))], {"UP": up}, None, (1,)
    )
    assert scored[0].excess[1] == pytest.approx(0.10)
    before = T0 - timedelta(days=5)
    early = score_reports(
        [ReportRef("UP", before, "bullish", 1, Decimal(100))], {"UP": up}, up, (1,)
    )
    assert early[0].excess[1] is None  # benchmark has no close at the report time
