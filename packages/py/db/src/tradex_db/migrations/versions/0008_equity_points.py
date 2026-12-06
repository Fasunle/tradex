"""Equity history for the dashboard chart (spec 011).

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-06
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(28, 10)


def upgrade() -> None:
    op.create_table(
        "equity_points",
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("equity", MONEY, nullable=False),
        sa.Column("cash", MONEY, nullable=False),
        sa.Column("trading_capital", MONEY, nullable=False),
        sa.PrimaryKeyConstraint("at", name=op.f("pk_equity_points")),
    )


def downgrade() -> None:
    op.drop_table("equity_points")
