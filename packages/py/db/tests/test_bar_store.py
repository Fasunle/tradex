from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine

from tradex_core.market import AssetClass, Bar, InstrumentRef, InstrumentSpec, Timeframe
from tradex_db.bar_store import SqlBarStore, UnknownInstrumentError
from tradex_db.base import Base
from tradex_db.models import Instrument

BTC = InstrumentRef("BTC/USD", "kraken", AssetClass.CRYPTO)
SPEC = InstrumentSpec(BTC, "USD", Decimal("0.1"), Decimal("0.00000001"), Decimal(5))
T0 = datetime(2026, 1, 1, tzinfo=UTC)
D = timedelta(days=1)


def bar(day: int, close: str = "97000.123456789") -> Bar:
    c = Decimal(close)
    return Bar(T0 + day * D, c, c + 10, c - 10, c, Decimal("12.00000001"))


@pytest.fixture
def engine() -> Engine:
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    return eng


@pytest.fixture
def store(engine: Engine) -> SqlBarStore:
    s = SqlBarStore(engine)
    s.ensure_instrument(BTC, SPEC)
    return s


def test_roundtrip_is_exact_and_utc(store: SqlBarStore) -> None:
    bars = [bar(d) for d in range(3)]
    assert store.upsert_bars(BTC, Timeframe.D1, bars) == 3
    out = store.read_bars(BTC, Timeframe.D1, T0, T0 + 3 * D)
    assert out == bars
    assert out[0].close == Decimal("97000.123456789")
    assert out[0].ts.tzinfo is UTC
    assert store.latest_ts(BTC, Timeframe.D1) == T0 + 2 * D


def test_range_is_half_open_and_timeframes_are_separate(store: SqlBarStore) -> None:
    store.upsert_bars(BTC, Timeframe.D1, [bar(d) for d in range(5)])
    assert [b.ts for b in store.read_bars(BTC, Timeframe.D1, T0 + D, T0 + 3 * D)] == [
        T0 + D,
        T0 + 2 * D,
    ]
    assert store.latest_ts(BTC, Timeframe.H1) is None
    assert store.read_bars(BTC, Timeframe.H1, T0, T0 + 5 * D) == []


def test_upsert_is_idempotent_and_overwrites_readjusted_bars(store: SqlBarStore) -> None:
    store.upsert_bars(BTC, Timeframe.D1, [bar(0), bar(1)])
    store.upsert_bars(BTC, Timeframe.D1, [bar(0), bar(1)])
    store.upsert_bars(BTC, Timeframe.D1, [bar(1, "50")])
    out = store.read_bars(BTC, Timeframe.D1, T0, T0 + 2 * D)
    assert [b.close for b in out] == [Decimal("97000.123456789"), Decimal(50)]
    assert store.upsert_bars(BTC, Timeframe.D1, []) == 0


def test_upsert_chunks_large_batches(store: SqlBarStore) -> None:
    bars = [Bar(T0 + timedelta(minutes=15 * i), 1, 2, 1, 2, 0) for i in range(2500)]  # type: ignore[arg-type]
    assert store.upsert_bars(BTC, Timeframe.M15, bars) == 2500
    assert store.latest_ts(BTC, Timeframe.M15) == bars[-1].ts


def test_ensure_instrument_creates_once_and_refreshes_rules(engine: Engine) -> None:
    s = SqlBarStore(engine)
    s.ensure_instrument(BTC, SPEC)
    s.ensure_instrument(BTC, InstrumentSpec(BTC, "USD", Decimal("0.5"), Decimal("0.0001"), None))
    with engine.connect() as c:
        rows = c.execute(select(Instrument)).all()
    assert len(rows) == 1
    assert rows[0].tick_size == Decimal("0.5")
    assert rows[0].min_notional is None
    assert rows[0].asset_class is AssetClass.CRYPTO
    # a fresh store (new process) resolves the existing row
    s2 = SqlBarStore(engine)
    s2.ensure_instrument(BTC, SPEC)
    s2.upsert_bars(BTC, Timeframe.D1, [bar(0)])


def test_unknown_instrument_and_dialect(engine: Engine) -> None:
    with pytest.raises(UnknownInstrumentError, match="ensure_instrument"):
        SqlBarStore(engine).latest_ts(BTC, Timeframe.D1)

    class FakeDialect:
        name = "mysql"

    class FakeEngine:
        dialect = FakeDialect()

    with pytest.raises(ValueError, match="mysql"):
        SqlBarStore(FakeEngine())  # type: ignore[arg-type]


def test_prices_with_different_digit_counts_store_on_sqlite(store: SqlBarStore) -> None:
    """Regression: text-stored decimals must not be compared as strings ('101' < '99')."""
    b = Bar(T0, Decimal(100), Decimal(101), Decimal(99), Decimal(100), Decimal(1))
    store.upsert_bars(BTC, Timeframe.D1, [b])
    assert store.read_bars(BTC, Timeframe.D1, T0, T0 + D) == [b]


def test_instrument_without_rules_is_stored_with_nulls_and_never_erased(engine: Engine) -> None:
    s = SqlBarStore(engine)
    s.ensure_instrument(BTC, None)
    s.upsert_bars(BTC, Timeframe.D1, [bar(0)])
    with engine.connect() as c:
        row = c.execute(select(Instrument)).one()
    assert (row.tick_size, row.lot_step, row.min_qty) == (None, None, None)
    assert row.asset_class is AssetClass.CRYPTO
    s.ensure_instrument(
        BTC, InstrumentSpec(BTC, "USD", Decimal(1), Decimal("1e-9"), None, Decimal("0.0001"))
    )
    s.ensure_instrument(BTC, None)  # rules unknown this time: keep what we had
    with engine.connect() as c:
        row = c.execute(select(Instrument)).one()
    assert (row.tick_size, row.lot_step, row.min_qty) == (
        Decimal(1),
        Decimal("1e-9"),
        Decimal("0.0001"),
    )


def test_list_instruments_and_stored_spec(engine: Engine) -> None:
    writer = SqlBarStore(engine)
    writer.ensure_instrument(BTC, SPEC)
    eth = InstrumentRef("ETH/USD", "kraken", AssetClass.CRYPTO)
    writer.ensure_instrument(eth, None)
    reader = SqlBarStore(engine)  # fresh process: learns ids from the table
    assert reader.list_instruments() == [eth, BTC] or reader.list_instruments() == sorted(
        [BTC, eth], key=str
    )
    assert reader.instrument_spec(BTC) == SPEC
    assert reader.instrument_spec(eth) is None
