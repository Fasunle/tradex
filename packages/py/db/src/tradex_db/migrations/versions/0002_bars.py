"""Price bars hypertable (spec 002).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

PRICE = sa.Numeric(28, 10)


def upgrade() -> None:
    op.create_table(
        "bars",
        sa.Column("instrument_id", sa.Integer(), nullable=False),
        sa.Column("timeframe", sa.String(8), nullable=False),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("open", PRICE, nullable=False),
        sa.Column("high", PRICE, nullable=False),
        sa.Column("low", PRICE, nullable=False),
        sa.Column("close", PRICE, nullable=False),
        sa.Column("volume", PRICE, nullable=False),
        sa.CheckConstraint(
            "open > 0 AND high > 0 AND low > 0 AND close > 0", name="ck_bars_prices_positive"
        ),
        sa.CheckConstraint("high >= low", name="ck_bars_high_gte_low"),
        sa.CheckConstraint("volume >= 0", name="ck_bars_volume_non_negative"),
        sa.ForeignKeyConstraint(
            ["instrument_id"], ["instruments.id"], name="fk_bars_instrument_id_instruments"
        ),
        sa.PrimaryKeyConstraint("instrument_id", "timeframe", "ts", name="pk_bars"),
    )
    # The primary key already serves every query; skip Timescale's extra ts index so the schema
    # matches the models exactly (drift test).
    op.execute(
        "SELECT create_hypertable('bars', 'ts', chunk_time_interval => INTERVAL '30 days',"
        " create_default_indexes => FALSE)"
    )


def downgrade() -> None:
    op.drop_table("bars")
