"""Bot health from daily marks, fills and the strategy's stored walk-forward (spec 012 D2)."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from tradex_api.bot_health import backtest_of, daily_returns, stat, worst
from tradex_api.drift import Status
from tradex_api.schemas import FillOut
from tradex_api.trades import realizations
from tradex_db.bot_marks_store import BotMark

D = Decimal
DAY0 = date(2026, 11, 1)


def mark(day: int, unrealized: str | None, allocation: str = "1000") -> BotMark:
    d = DAY0 + timedelta(days=day)
    at = datetime(d.year, d.month, d.day, 23, tzinfo=UTC)
    return BotMark("b", d, D(allocation), None if unrealized is None else D(unrealized), at)


def fill(fid: str, side: str, price: str, day: int, coid: str | None = None) -> FillOut:
    d = DAY0 + timedelta(days=day)
    return FillOut(
        fill_id=fid,
        client_order_id=coid or fid,
        bot_id="b",
        symbol="BTC/USD",
        side=side,
        quantity=D(1),
        price=D(price),
        fee=D(0),
        at=datetime(d.year, d.month, d.day, 12, tzinfo=UTC),
        fee_quantity=D(0),
    )


def test_daily_returns_add_realized_and_unrealized_changes_over_the_prior_allocation() -> None:
    marks = [mark(0, "0"), mark(1, "10"), mark(2, "0", allocation="2000"), mark(3, "20")]
    # Bought at 100 on day 1, sold at 130 on day 2: +30 realized that day.
    fills = [fill("f1", "buy", "100", 1), fill("f2", "sell", "130", 2)]
    got = daily_returns(marks, realizations(fills))
    # day1: +10/1000; day2: (30 + 0) - 10 = +20 over 1000; day3: +20 over the new 2000.
    assert got == pytest.approx([0.01, 0.02, 0.01])


def test_unknown_unrealized_carries_the_last_known_value_and_starts_at_zero() -> None:
    marks = [mark(0, None), mark(1, "5"), mark(2, None), mark(3, "0")]
    assert daily_returns(marks, []) == pytest.approx([0.005, 0.0, -0.005])


def test_a_day_after_a_zero_allocation_has_no_return() -> None:
    marks = [mark(0, "0", allocation="0"), mark(1, "5"), mark(2, "15")]
    assert daily_returns(marks, []) == pytest.approx([0.01])


def test_no_marks_or_one_mark_has_no_returns() -> None:
    assert daily_returns([], []) == []
    assert daily_returns([mark(0, "3")], []) == []


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {},
        {"returns": "x", "periods_per_year": 365},
        {"returns": [0.1, "a"], "periods_per_year": 365},
        {"returns": [0.1, True], "periods_per_year": 365},
        {"returns": [0.1], "periods_per_year": "365"},
        {"returns": [0.1], "periods_per_year": 0},
    ],
)
def test_a_malformed_walkforward_snapshot_is_ignored(payload: object) -> None:
    assert backtest_of(payload) is None  # type: ignore[arg-type]


def test_a_walkforward_snapshot_becomes_a_backtest() -> None:
    b = backtest_of({"returns": [0.1, -0.05, 1], "periods_per_year": 252})
    assert b is not None
    assert (list(b.returns), b.periods_per_year) == ([0.1, -0.05, 1.0], 252)


def test_worst_known_status_wins() -> None:
    assert worst([]) is Status.UNKNOWN
    assert worst([Status.UNKNOWN]) is Status.UNKNOWN
    assert worst([Status.UNKNOWN, Status.GREEN]) is Status.GREEN
    assert worst([Status.GREEN, Status.YELLOW, Status.UNKNOWN]) is Status.YELLOW
    assert worst([Status.YELLOW, Status.RED, Status.GREEN]) is Status.RED


def test_stat_is_six_places_and_drops_non_finite() -> None:
    assert stat(None) is None
    assert stat(float("nan")) is None
    assert stat(float("inf")) is None
    assert stat(0.1234567) == D("0.123457")
    assert stat(np.float64(-0.5)) == D("-0.500000")


@given(st.lists(st.integers(-50, 50), min_size=2, max_size=40))
def test_returns_compound_back_to_the_total_pnl_over_a_fixed_allocation(steps: list[int]) -> None:
    """With a constant allocation, the daily P&Ls add up to the last mark (simple returns)."""
    cumulative = np.cumsum(steps)
    marks = [mark(i, str(v)) for i, v in enumerate(cumulative)]
    got = daily_returns(marks, [])
    assert len(got) == len(steps) - 1
    assert sum(got) * 1000 == pytest.approx(float(cumulative[-1] - cumulative[0]))
