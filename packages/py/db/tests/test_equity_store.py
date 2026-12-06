"""Equity history (spec 011 D4): one point per 5 minutes, a close per day kept forever."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from itertools import pairwise

from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

from tradex_db.base import Base
from tradex_db.equity_store import INTRADAY_KEEP, MIN_SPACING, SqlEquityStore

T0 = datetime(2026, 12, 7, 15, tzinfo=UTC)


def make_db() -> Engine:
    engine = create_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return engine


def record(store: SqlEquityStore, at: datetime, equity: str = "100") -> bool:
    return store.record(at, equity=Decimal(equity), cash=Decimal(50), trading_capital=Decimal(90))


def test_records_at_most_one_point_per_five_minutes() -> None:
    store = SqlEquityStore(make_db())
    assert record(store, T0)
    assert not record(store, T0 + timedelta(minutes=4, seconds=59))
    assert record(store, T0 + MIN_SPACING, "101.5")
    points = store.points()
    assert [p.at for p in points] == [T0, T0 + MIN_SPACING]
    assert points[1].equity == Decimal("101.5")
    assert (points[1].cash, points[1].trading_capital) == (Decimal(50), Decimal(90))


def test_a_new_utc_day_always_gets_a_point() -> None:
    store = SqlEquityStore(make_db())
    late = datetime(2026, 12, 7, 23, 58, tzinfo=UTC)
    assert record(store, late)
    assert record(store, late + timedelta(minutes=3))  # 00:01 the next day


def test_points_since_and_ignores_older_or_equal_times() -> None:
    store = SqlEquityStore(make_db())
    record(store, T0)
    record(store, T0 + timedelta(hours=1))
    assert not record(store, T0 + timedelta(minutes=30))  # older than the last point
    assert [p.at for p in store.points(since=T0 + timedelta(minutes=1))] == [
        T0 + timedelta(hours=1)
    ]


def test_old_intraday_points_are_pruned_but_each_day_keeps_its_close() -> None:
    store = SqlEquityStore(make_db())
    day = datetime(2026, 10, 1, 14, tzinfo=UTC)
    for minutes in (0, 10, 20):
        record(store, day + timedelta(minutes=minutes), str(100 + minutes))
    recent = day + INTRADAY_KEEP + timedelta(days=2)
    record(store, recent)
    record(store, recent + timedelta(minutes=10))
    kept = store.points()
    assert [p.at for p in kept] == [
        day + timedelta(minutes=20),  # the old day's close
        recent,
        recent + timedelta(minutes=10),
    ]
    assert kept[0].equity == Decimal(120)


@settings(max_examples=50, deadline=None)
@given(st.lists(st.integers(min_value=1, max_value=60 * 24 * 3), min_size=1, max_size=60))
def test_spacing_and_daily_closes_hold_for_any_schedule(gaps: list[int]) -> None:
    store = SqlEquityStore(make_db())
    at, days = T0, set()
    for gap in gaps:
        at += timedelta(minutes=gap)
        record(store, at)
        days.add(at.date())
    points = store.points()
    assert {p.at.date() for p in points} == days  # every day that had a call has a point
    for a, b in pairwise(points):
        assert b.at > a.at
        assert b.at - a.at >= MIN_SPACING or b.at.date() != a.at.date()
