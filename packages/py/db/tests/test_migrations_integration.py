"""Run against the dev database: uv run pytest -m integration (needs docker compose up)."""

import os
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError

from tradex_core.market import AssetClass, Bar, InstrumentRef, InstrumentSpec, Timeframe
from tradex_db import models  # noqa: F401  (register models)
from tradex_db.bar_store import SqlBarStore
from tradex_db.base import Base
from tradex_db.bot_marks_store import SqlBotMarkStore

pytestmark = pytest.mark.integration

URL = os.environ.get(
    "TRADEX_TEST_DATABASE_URL", "postgresql+psycopg://tradex:tradex@127.0.0.1:5432/tradex_test"
)
INI = os.path.join(os.path.dirname(__file__), "..", "alembic.ini")


@pytest.fixture(scope="module")
def cfg() -> Config:
    admin = create_engine(URL.rsplit("/", 1)[0] + "/tradex", isolation_level="AUTOCOMMIT")
    db = URL.rsplit("/", 1)[1]
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{db}" WITH (FORCE)'))
        c.execute(text(f'CREATE DATABASE "{db}"'))
    admin.dispose()
    config = Config(INI)
    config.attributes["url"] = URL
    return config


def test_upgrade_downgrade_upgrade(cfg: Config) -> None:
    command.upgrade(cfg, "head")
    engine = create_engine(URL)
    assert {"instruments", "bots", "capital_ledger", "audit_log", "bars"} <= set(
        inspect(engine).get_table_names()
    )
    command.downgrade(cfg, "base")
    assert "capital_ledger" not in inspect(engine).get_table_names()
    command.upgrade(cfg, "head")
    engine.dispose()


def test_ledger_is_append_only(cfg: Config) -> None:
    command.upgrade(cfg, "head")
    engine = create_engine(URL)
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO capital_ledger"
                " (entry_group_id, entry_type, bucket, venue, amount, currency)"
                " VALUES (:g, 'deposit', 'trading', 'alpaca', :a, 'USD')"
            ),
            {"g": uuid.uuid4(), "a": Decimal("100.0000000001")},
        )
        stored = c.execute(text("SELECT amount FROM capital_ledger")).scalar_one()
    assert stored == Decimal("100.0000000001")
    for stmt in ("UPDATE capital_ledger SET amount = 1", "DELETE FROM capital_ledger"):
        with pytest.raises(DBAPIError, match="append-only"), engine.begin() as c:
            c.execute(text(stmt))
    engine.dispose()


def test_migrations_match_models(cfg: Config) -> None:
    """The hand-written migration must produce exactly the schema the models describe."""
    command.upgrade(cfg, "head")
    engine = create_engine(URL)
    with engine.connect() as c:
        diff = compare_metadata(MigrationContext.configure(c), Base.metadata)
    engine.dispose()
    assert diff == []


def test_timescale_extension_enabled(cfg: Config) -> None:
    command.upgrade(cfg, "head")
    engine = create_engine(URL)
    with engine.connect() as c:
        assert (
            c.execute(
                text("SELECT count(*) FROM pg_extension WHERE extname='timescaledb'")
            ).scalar_one()
            == 1
        )
    engine.dispose()


def test_bars_is_a_hypertable(cfg: Config) -> None:
    command.upgrade(cfg, "head")
    engine = create_engine(URL)
    with engine.connect() as c:
        names = c.execute(
            text("SELECT hypertable_name FROM timescaledb_information.hypertables")
        ).scalars()
        assert "bars" in set(names)
    engine.dispose()


def test_bar_store_roundtrip_on_postgres(cfg: Config) -> None:
    command.upgrade(cfg, "head")
    engine = create_engine(URL)
    ref = InstrumentRef("SPY", "alpaca", AssetClass.EQUITY)
    t0 = datetime(2026, 1, 5, 5, tzinfo=UTC)
    bars = [
        Bar(
            t0 + timedelta(days=i),
            Decimal("590.1234567891"),
            Decimal(600),
            Decimal(580),
            Decimal("595.5"),
            Decimal(1_000_000),
        )
        for i in range(3)
    ]
    store = SqlBarStore(engine)
    store.ensure_instrument(ref, InstrumentSpec(ref, "USD", Decimal("0.01"), Decimal(1), None))
    store.upsert_bars(ref, Timeframe.D1, bars)
    store.upsert_bars(ref, Timeframe.D1, bars)  # idempotent
    assert store.read_bars(ref, Timeframe.D1, t0, t0 + timedelta(days=3)) == bars
    assert store.latest_ts(ref, Timeframe.D1) == bars[-1].ts
    engine.dispose()


def test_bot_marks_roundtrip_on_postgres(cfg: Config) -> None:
    command.upgrade(cfg, "head")
    engine = create_engine(URL)
    store = SqlBotMarkStore(engine)
    at = datetime(2026, 12, 7, 23, 59, tzinfo=UTC)
    store.record(at, "pg-bot", allocation=Decimal("1000.1234567891"), unrealized_pnl=None)
    store.record(at, "pg-bot", allocation=Decimal(1000), unrealized_pnl=Decimal("-2.5"))
    (mark,) = store.marks(bot_id="pg-bot")
    assert (mark.day, mark.allocation, mark.unrealized_pnl) == (
        at.date(),
        Decimal(1000),
        Decimal("-2.5"),
    )
    engine.dispose()


def test_coin_fees_on_a_database_that_already_has_trades(cfg: Config) -> None:
    """Migration 0012 (spec 020): old rows get no fee, positions count what was received, and
    the database refuses an impossible fee."""
    command.downgrade(cfg, "0011")
    engine = create_engine(URL)
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO orders (client_order_id, bot_id, symbol, venue, asset_class, side,"
                " role, order_type, quantity, limit_price, status, filled_quantity,"
                " notional_filled, fees, detail, created_at, updated_at) VALUES ('fee-o', 'fee-b',"
                " 'BTC/USD', 'alpaca', 'crypto', 'buy', 'entry', 'limit', 0.000391988, 51023.54,"
                " 'filled', 0.000391988, 20.0006, 0, '', now(), now())"
            )
        )
        c.execute(
            text(
                "INSERT INTO fills (fill_id, client_order_id, quantity, price, fee, at)"
                " VALUES ('fee-f', 'fee-o', 0.000391988, 51023.54, 0, now())"
            )
        )
    command.upgrade(cfg, "head")
    position = text("SELECT quantity FROM positions WHERE bot_id = 'fee-b'")
    with engine.begin() as c:
        assert c.execute(text("SELECT fee_quantity, fee_settled FROM orders")).all() == [(0, False)]
        assert c.execute(position).scalar_one() == Decimal("0.000391988")
        c.execute(text("UPDATE fills SET fee_quantity = 0.00000098"))
        c.execute(text("UPDATE orders SET fee_quantity = 0.00000098, fee_settled = true"))
        assert c.execute(position).scalar_one() == Decimal("0.000391008")
    for stmt in (
        "UPDATE orders SET fee_quantity = -0.0000000001",
        "UPDATE orders SET fee_quantity = 0.0003919881",
        "UPDATE orders SET fee_settled = false",
        "UPDATE fills SET fee_quantity = -0.0000000001",
        "UPDATE fills SET fee_quantity = quantity",
    ):
        with pytest.raises(DBAPIError, match="coin_fee"), engine.begin() as c:
            c.execute(text(stmt))
    command.downgrade(cfg, "0011")
    with engine.connect() as c:
        assert c.execute(position).scalar_one() == Decimal("0.000391988")
    command.upgrade(cfg, "head")
    engine.dispose()
