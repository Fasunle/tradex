"""Run against the dev database: uv run pytest -m integration (needs docker compose up)."""

import os
import uuid
from decimal import Decimal

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError

from tradex_db import models  # noqa: F401  (register models)
from tradex_db.base import Base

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
    assert {"instruments", "bots", "capital_ledger", "audit_log"} <= set(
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
