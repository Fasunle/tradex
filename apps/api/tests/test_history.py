"""Equity history maths (spec 011): returns exclude deposits, drawdown, benchmark, goal progress."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from tradex_api.history import Goal, build, daily_closes, goal_progress, summarize
from tradex_db.equity_store import EquityPoint

D = Decimal
T0 = datetime(2026, 1, 5, 21, tzinfo=UTC)


def pts(*equities: str | int, step: timedelta = timedelta(days=1)) -> list[EquityPoint]:
    return [EquityPoint(T0 + i * step, D(e), D(0), D(0)) for i, e in enumerate(equities)]


def test_growth_and_drawdown_without_flows() -> None:
    rows = build(pts(100, 110, 99, 120), flows=[], closes=[])
    assert [r.growth for r in rows] == [D(100), D(110), D(99), D(120)]
    assert [r.drawdown for r in rows] == [D(0), D(0), D("0.1"), D(0)]
    assert all(r.benchmark is None for r in rows)


def test_a_deposit_is_not_a_gain_and_a_withdrawal_is_not_a_drawdown() -> None:
    flows = [(T0 + timedelta(days=1, hours=-1), D(1000)), (T0 + timedelta(days=2), D(-500))]
    rows = build(pts(1000, 2000, 1500), flows=flows, closes=[])
    assert [r.equity for r in rows] == [D(1000), D(2000), D(1500)]
    assert [r.growth for r in rows] == [D(1000), D(1000), D(1000)]
    assert all(r.drawdown == 0 for r in rows)
    assert summarize(rows).return_ex_deposits == 0


def test_drawdown_is_exactly_zero_where_the_drawn_line_is_back_at_its_peak() -> None:
    # Regression (found by the property test): 125 → 82 → 125 grows the index by two divisions
    # whose product rounds just under 1, while start * index rounds back to exactly 125.
    rows = build(pts(125, 82, 125), flows=[], closes=[])
    assert rows[2].growth == rows[0].growth
    assert rows[2].drawdown == 0


def test_an_account_that_starts_empty_measures_drawdown_on_its_returns() -> None:
    deposit = [(T0 + timedelta(days=2, hours=-1), D(100))]
    rows = build(pts(0, 0, 100, 50), flows=deposit, closes=[])
    assert all(r.growth == 0 for r in rows)  # nothing to grow: the line stays at 0
    assert [r.drawdown for r in rows] == [D(0), D(0), D(0), D("0.5")]


def test_flows_before_the_first_point_are_already_in_its_equity() -> None:
    rows = build(pts(1000, 1100), flows=[(T0 - timedelta(days=3), D(1000))], closes=[])
    assert summarize(rows).return_ex_deposits == D("0.1")


def test_benchmark_is_rebased_to_the_first_equity_and_steps_with_daily_closes() -> None:
    closes = [(T0 + timedelta(days=1), D(400)), (T0 + timedelta(days=2, hours=-2), D(440))]
    rows = build(pts(100, 100, 100, 100), flows=[], closes=closes)
    assert [r.benchmark for r in rows] == [None, D(100), D(110), D(110)]


def test_summary() -> None:
    s = summarize(build(pts(100, 120, 90, 108), flows=[], closes=[]))
    assert (s.start_equity, s.end_equity) == (D(100), D(108))
    assert s.return_ex_deposits == D("0.08")
    assert s.max_drawdown == D("0.25")
    assert s.current_drawdown == D("0.1")
    empty = summarize([])
    assert empty.start_equity is None
    assert empty.return_ex_deposits == 0


def test_daily_closes_keep_the_last_point_of_each_utc_day() -> None:
    points = pts(1, 2, 3, 4, 5, step=timedelta(hours=10))  # 21:00, 07:00, 17:00, 03:00, 13:00
    assert [p.equity for p in daily_closes(points)] == [D(1), D(3), D(5)]


def test_goal_progress_on_and_off_track() -> None:
    goal = Goal(
        starting_capital=D(10_000),
        target_annual_return=D("0.2"),
        horizon_years=D(2),
        monthly_contribution=D(100),
        max_drawdown=D("0.15"),
    )
    a_year = T0 + timedelta(days=365.25)
    rows = build(
        [EquityPoint(T0, D(10_000), D(0), D(0)), EquityPoint(a_year, D(12_500), D(0), D(0))],
        flows=[],
        closes=[],
    )
    p = goal_progress(goal, rows, a_year)
    assert p is not None
    assert p.elapsed_years == D(1)
    assert p.required_return_to_date == D("0.2")
    assert p.actual_return_to_date == D("0.25")
    assert p.on_track is True
    assert p.target_value == D("16800.00")  # 10,000 * 1.2^2 + 100 * 12 * 2
    assert p.current_drawdown == 0
    behind = build(pts(10_000, 10_500, step=timedelta(days=365.25)), flows=[], closes=[])
    late = goal_progress(goal, behind, a_year)
    assert late is not None
    assert late.on_track is False
    assert goal_progress(goal, [], a_year) is None


equities = st.lists(st.integers(min_value=1, max_value=10**7), min_size=1, max_size=40)
flow = st.integers(min_value=-(10**6), max_value=10**6)


@settings(max_examples=200, deadline=None)
@given(equities, st.lists(st.tuples(st.integers(0, 40), flow), max_size=10))
def test_drawdown_is_between_zero_and_one_and_zero_at_each_new_peak(
    values: list[int], raw_flows: list[tuple[int, int]]
) -> None:
    flows = [(T0 + timedelta(days=d, hours=-1), D(a)) for d, a in raw_flows]
    rows = build(pts(*values), flows=flows, closes=[])
    peak = D(0)
    for r in rows:
        assert 0 <= r.drawdown <= 1
        if r.growth >= peak:
            assert r.drawdown == 0
            peak = r.growth
