"""Per-bot daily marks for the health status and analytics (spec 012 D2).

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-06
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(28, 10)


def upgrade() -> None:
    op.create_table(
        "bot_daily_marks",
        sa.Column("bot_id", sa.String(80), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("allocation", MONEY, nullable=False),
        sa.Column("unrealized_pnl", MONEY, nullable=True),
        sa.Column("marked_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("bot_id", "day", name=op.f("pk_bot_daily_marks")),
    )


def downgrade() -> None:
    op.drop_table("bot_daily_marks")
