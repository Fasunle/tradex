from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine

from tradex_db.types import ExactNumeric, UtcDateTime

# Engines are lazy: no connection is opened, we only need their dialects.
PG = create_engine("postgresql+psycopg://").dialect
LITE = create_engine("sqlite://").dialect


def test_exact_numeric() -> None:
    t = ExactNumeric()
    assert t.process_bind_param(Decimal("1.10"), LITE) == "1.10"
    assert t.process_bind_param(Decimal("1.10"), PG) == Decimal("1.10")
    assert t.process_bind_param(None, PG) is None
    assert t.process_result_value("0.1", LITE) == Decimal("0.1")
    assert t.process_result_value(None, LITE) is None
    with pytest.raises(TypeError, match="Decimal"):
        t.process_bind_param(0.1, PG)  # type: ignore[arg-type]
    assert "NUMERIC(28, 10)" in str(t.load_dialect_impl(PG).compile(dialect=PG))


def test_utc_datetime() -> None:
    t = UtcDateTime()
    lagos = timezone(timedelta(hours=1))
    assert t.process_bind_param(datetime(2026, 1, 1, 1, tzinfo=lagos), PG) == datetime(
        2026, 1, 1, tzinfo=UTC
    )
    assert t.process_bind_param(None, PG) is None
    with pytest.raises(ValueError, match="naive"):
        t.process_bind_param(datetime(2026, 1, 1), PG)  # noqa: DTZ001
    assert t.process_result_value(datetime(2026, 1, 1), LITE) == datetime(2026, 1, 1, tzinfo=UTC)  # noqa: DTZ001
    assert t.process_result_value(datetime(2026, 1, 1, 1, tzinfo=lagos), PG).hour == 0  # type: ignore[union-attr]
    assert t.process_result_value(None, PG) is None
