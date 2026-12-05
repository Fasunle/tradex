"""Foundation tables: instruments, bots, capital_ledger (append-only), audit_log.

Revision ID: 0001
Revises:
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

MONEY = sa.Numeric(28, 10)


def _enum(name: str, *values: str) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=False, length=32)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS timescaledb")

    op.create_table(
        "instruments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("symbol", sa.String(32), nullable=False),
        sa.Column("venue", sa.String(32), nullable=False),
        sa.Column("asset_class", _enum("asset_class", "equity", "crypto", "fx"), nullable=False),
        sa.Column("quote_currency", sa.String(10), nullable=False),
        sa.Column("tick_size", MONEY, nullable=False),
        sa.Column("lot_step", MONEY, nullable=False),
        sa.Column("min_notional", MONEY, nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("tick_size > 0", name="ck_instruments_tick_size_positive"),
        sa.CheckConstraint("lot_step > 0", name="ck_instruments_lot_step_positive"),
        sa.UniqueConstraint("venue", "symbol", name="uq_instruments_venue_symbol"),
        sa.PrimaryKeyConstraint("id", name="pk_instruments"),
    )

    op.create_table(
        "bots",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("strategy", sa.String(64), nullable=False),
        sa.Column(
            "asset_class", _enum("bot_asset_class", "equity", "crypto", "fx"), nullable=False
        ),
        sa.Column("allocation", MONEY, nullable=False),
        sa.Column("allocation_currency", sa.String(10), nullable=False),
        sa.Column("max_open_positions", sa.Integer(), nullable=False),
        sa.Column("autonomy_level", sa.Integer(), nullable=False),
        sa.Column("status", _enum("bot_status", "running", "paused", "halted"), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("allocation >= 0", name="ck_bots_allocation_non_negative"),
        sa.CheckConstraint("max_open_positions > 0", name="ck_bots_max_open_positions_positive"),
        sa.CheckConstraint("autonomy_level BETWEEN 0 AND 3", name="ck_bots_autonomy_level_range"),
        sa.PrimaryKeyConstraint("id", name="pk_bots"),
        sa.UniqueConstraint("name", name="uq_bots_name"),
    )

    op.create_table(
        "capital_ledger",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("entry_group_id", sa.Uuid(), nullable=False),
        sa.Column(
            "entry_type",
            _enum(
                "ledger_entry_type",
                "deposit",
                "withdrawal",
                "realized_pnl",
                "fee",
                "sweep_to_vault",
                "unlock_from_vault",
                "allocation_change",
            ),
            nullable=False,
        ),
        sa.Column("bucket", _enum("ledger_bucket", "trading", "vault", "external"), nullable=False),
        sa.Column("venue", sa.String(32), nullable=False),
        sa.Column("bot_id", sa.Uuid(), nullable=True),
        sa.Column("amount", MONEY, nullable=False),
        sa.Column("currency", sa.String(10), nullable=False),
        sa.Column("reference", sa.String(128), nullable=True),
        sa.Column("approved_by", sa.String(64), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("amount <> 0", name="ck_capital_ledger_amount_non_zero"),
        sa.ForeignKeyConstraint(["bot_id"], ["bots.id"], name="fk_capital_ledger_bot_id_bots"),
        sa.PrimaryKeyConstraint("id", name="pk_capital_ledger"),
    )
    op.create_index("ix_capital_ledger_entry_group_id", "capital_ledger", ["entry_group_id"])

    # Append-only: the ledger can never be edited or deleted (ai-docs/09 §7, ai-docs/10 §2a).
    op.execute(
        """
        CREATE FUNCTION capital_ledger_block_changes() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'capital_ledger is append-only (% blocked)', TG_OP;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER capital_ledger_append_only
        BEFORE UPDATE OR DELETE ON capital_ledger
        FOR EACH ROW EXECUTE FUNCTION capital_ledger_block_changes();
        """
    )
    op.execute(
        """
        CREATE TRIGGER capital_ledger_no_truncate
        BEFORE TRUNCATE ON capital_ledger
        FOR EACH STATEMENT EXECUTE FUNCTION capital_ledger_block_changes();
        """
    )

    op.create_table(
        "audit_log",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor", sa.String(64), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("prev_hash", sa.String(64), nullable=False),
        sa.Column("hash", sa.String(64), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_audit_log"),
        sa.UniqueConstraint("hash", name="uq_audit_log_hash"),
    )


def downgrade() -> None:
    op.drop_table("audit_log")
    op.execute("DROP TRIGGER IF EXISTS capital_ledger_no_truncate ON capital_ledger")
    op.execute("DROP TRIGGER IF EXISTS capital_ledger_append_only ON capital_ledger")
    op.drop_index("ix_capital_ledger_entry_group_id", table_name="capital_ledger")
    op.drop_table("capital_ledger")
    op.execute("DROP FUNCTION IF EXISTS capital_ledger_block_changes()")
    op.drop_table("bots")
    op.drop_table("instruments")
    # The timescaledb extension is left installed: other databases/objects may rely on it.
