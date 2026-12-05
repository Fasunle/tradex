"""Schema invariants that don't need a database (money columns exact, constraints present)."""

from sqlalchemy import Float, Numeric
from sqlalchemy.schema import CheckConstraint

from tradex_db import models  # noqa: F401
from tradex_db.base import Base
from tradex_db.types import ExactNumeric


def test_expected_foundation_tables_exist() -> None:
    assert {"instruments", "bots", "capital_ledger", "audit_log"} <= set(Base.metadata.tables)


def test_no_float_columns_anywhere() -> None:
    """Money path rule: never floats (ai-docs/10 §2a)."""
    for table in Base.metadata.tables.values():
        for col in table.columns:
            assert not isinstance(col.type, Float), f"{table.name}.{col.name} is a float column"


def test_money_columns_are_exact_numeric() -> None:
    money_cols = [
        ("bots", "allocation"),
        ("capital_ledger", "amount"),
        ("instruments", "tick_size"),
        ("instruments", "lot_step"),
        ("instruments", "min_notional"),
        ("orders", "quantity"),
        ("orders", "limit_price"),
        ("orders", "filled_quantity"),
        ("orders", "notional_filled"),
        ("orders", "fees"),
        ("fills", "quantity"),
        ("fills", "price"),
        ("fills", "fee"),
        ("external_transfers", "amount"),
    ]
    for table, col in money_cols:
        t = Base.metadata.tables[table].c[col].type
        if isinstance(t, ExactNumeric):  # NUMERIC(28,10) on Postgres, exact text on SQLite
            t = t.impl
        assert isinstance(t, Numeric)
        assert t.asdecimal
        assert t.scale is not None
        assert t.scale >= 8


def _check_names(table: str) -> set[str]:
    # The naming convention renders names as ck_<table>_<name>; compare on the short name.
    prefix = f"ck_{table}_"
    return {
        str(c.name).removeprefix(prefix)
        for c in Base.metadata.tables[table].constraints
        if isinstance(c, CheckConstraint)
    }


def test_safety_check_constraints_present() -> None:
    assert {
        "allocation_non_negative",
        "autonomy_level_range",
        "max_open_positions_positive",
    } <= _check_names("bots")
    assert "amount_non_zero" in _check_names("capital_ledger")
    assert {"tick_size_positive", "lot_step_positive"} <= _check_names("instruments")


def test_timestamps_are_timezone_aware() -> None:
    for table in Base.metadata.tables.values():
        for col in table.columns:
            if col.name.endswith("_at"):
                assert getattr(col.type, "timezone", False), (
                    f"{table.name}.{col.name} must be timezone-aware"
                )


def test_enums_store_lowercase_values() -> None:
    col = Base.metadata.tables["capital_ledger"].c["entry_type"]
    assert "sweep_to_vault" in col.type.enums  # type: ignore[attr-defined]
