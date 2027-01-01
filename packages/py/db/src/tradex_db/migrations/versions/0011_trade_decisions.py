"""Trade journal: every decision with the market conditions at that moment (spec 019).

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-31
"""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

EXACT = sa.Numeric(28, 10)
INDEXED = ("at", "bot_id", "reservation_id", "client_order_id")


def upgrade() -> None:
    op.create_table(
        "trade_decisions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("bot_id", sa.String(80), nullable=False),
        sa.Column("strategy", sa.String(64), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("symbol", sa.String(32), nullable=False),
        sa.Column("asset_class", sa.String(16), nullable=False),
        sa.Column("intent", sa.String(8), nullable=False),
        sa.Column("price", EXACT, nullable=False),
        sa.Column("stop", EXACT, nullable=True),
        sa.Column("strength", EXACT, nullable=True),
        sa.Column("reason", sa.String(1000), nullable=False),
        sa.Column("regime", sa.String(16), nullable=False),
        sa.Column("facts", sa.JSON(), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("detail", sa.String(500), nullable=False),
        sa.Column("reservation_id", sa.String(64), nullable=True),
        sa.Column("client_order_id", sa.String(64), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_trade_decisions")),
    )
    for name in INDEXED:
        op.create_index(op.f(f"ix_trade_decisions_{name}"), "trade_decisions", [name])


def downgrade() -> None:
    op.drop_table("trade_decisions")
