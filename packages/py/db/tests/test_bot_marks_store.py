"""Per-bot daily marks (spec 012 D2): one row per bot and UTC day, the last publish wins."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

from tradex_db.base import Base
from tradex_db.bot_marks_store import BotMark, SqlBotMarkStore

T0 = datetime(2026, 12, 7, 15, tzinfo=UTC)
D = Decimal


def make_db() -> Engine:
    engine = create_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return engine


def test_the_last_mark_of_the_day_wins() -> None:
    store = SqlBotMarkStore(make_db())
    store.record(T0, "a", allocation=D(1000), unrealized_pnl=D("12.5"))
    store.record(T0 + timedelta(hours=2), "a", allocation=D(1200), unrealized_pnl=D(-3))
    assert store.marks() == [
        BotMark("a", date(2026, 12, 7), D(1200), D(-3), T0 + timedelta(hours=2))
    ]


def test_an_unknown_price_keeps_the_days_last_known_unrealized() -> None:
    store = SqlBotMarkStore(make_db())
    store.record(T0, "a", allocation=D(1000), unrealized_pnl=None)
    assert store.marks()[0].unrealized_pnl is None
    store.record(T0 + timedelta(minutes=1), "a", allocation=D(1000), unrealized_pnl=D(7))
    store.record(T0 + timedelta(minutes=2), "a", allocation=D(900), unrealized_pnl=None)
    mark = store.marks()[0]
    assert (mark.allocation, mark.unrealized_pnl) == (D(900), D(7))


def test_marks_by_bot_and_day_filtered() -> None:
    store = SqlBotMarkStore(make_db())
    for i in range(3):
        at = T0 + timedelta(days=i)
        store.record(at, "b", allocation=D(500), unrealized_pnl=D(i))
        store.record(at, "a", allocation=D(1000), unrealized_pnl=D(0))
    assert [(m.bot_id, m.day.day) for m in store.marks()] == [
        ("a", 7),
        ("a", 8),
        ("a", 9),
        ("b", 7),
        ("b", 8),
        ("b", 9),
    ]
    assert [m.unrealized_pnl for m in store.marks(bot_id="b", since=date(2026, 12, 8))] == [
        D(1),
        D(2),
    ]


def test_an_older_publish_never_overwrites_a_newer_one() -> None:
    store = SqlBotMarkStore(make_db())
    store.record(T0, "a", allocation=D(1000), unrealized_pnl=D(5))
    store.record(T0 - timedelta(minutes=1), "a", allocation=D(1), unrealized_pnl=D(1))
    assert store.marks()[0].unrealized_pnl == D(5)
