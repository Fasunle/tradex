from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from tradex_db.base import Base
from tradex_db.research_store import SqlResearchStore

T0 = datetime(2026, 12, 5, 22, tzinfo=UTC)


def _store() -> SqlResearchStore:
    engine = create_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return SqlResearchStore(engine)


def _add(store: SqlResearchStore, symbol: str, at: datetime, verdict: str = "bullish") -> None:
    store.add(
        symbol=symbol,
        as_of=at,
        model="claude-opus-5-5",
        verdict=verdict,
        conviction=3,
        horizon_days=20,
        entry_price=Decimal("101.25"),
        cost_usd=Decimal("0.123456"),
        unverified_sources=0,
        payload={"symbol": symbol, "verdict": verdict},
    )


def test_latest_returns_the_newest_report_since_a_time() -> None:
    store = _store()
    _add(store, "AAPL", T0 - timedelta(days=2), "bearish")
    _add(store, "AAPL", T0, "bullish")
    _add(store, "MSFT", T0)
    latest = store.latest("AAPL", T0 - timedelta(days=5))
    assert latest is not None
    assert latest.verdict == "bullish"
    assert latest.as_of == T0
    assert latest.entry_price == Decimal("101.25")
    assert latest.cost_usd == Decimal("0.123456")
    assert latest.payload == {"symbol": "AAPL", "verdict": "bullish"}
    assert store.latest("AAPL", T0 + timedelta(seconds=1)) is None
    assert store.latest("NOPE", T0 - timedelta(days=5)) is None


def test_between_lists_reports_in_time_order() -> None:
    store = _store()
    _add(store, "MSFT", T0)
    _add(store, "AAPL", T0)
    _add(store, "AAPL", T0 - timedelta(days=10))
    rows = store.between(T0 - timedelta(days=1), T0 + timedelta(days=1))
    assert [r.symbol for r in rows] == ["AAPL", "MSFT"]


def test_naive_times_are_rejected() -> None:
    with pytest.raises(Exception, match="timezone"):
        _add(_store(), "AAPL", datetime(2026, 12, 5))  # noqa: DTZ001
