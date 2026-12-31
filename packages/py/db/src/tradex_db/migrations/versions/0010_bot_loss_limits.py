"""Per-bot loss limits and the P&L marks they are measured against (spec 015).

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-31
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(28, 10)
# Existing bots get the approved defaults; new rows always carry their own values.
DEFAULTS = {
    "stop_loss": "0.01",
    "risk_per_trade": "0.005",
    "daily_loss": "0.02",
    "max_loss": "0.10",
}


def upgrade() -> None:
    for name, value in DEFAULTS.items():
        op.add_column("bots", sa.Column(name, MONEY, nullable=False, server_default=value))
        op.alter_column("bots", name, server_default=None)
    op.create_table(
        "bot_loss_states",
        sa.Column("bot_id", sa.String(80), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("day_start_pnl", MONEY, nullable=False),
        sa.Column("peak_pnl", MONEY, nullable=False),
        sa.Column("last_pnl", MONEY, nullable=False),
        sa.Column("day_stopped", sa.Boolean(), nullable=False),
        sa.Column("halted", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("bot_id", name=op.f("pk_bot_loss_states")),
    )


def downgrade() -> None:
    op.drop_table("bot_loss_states")
    for name in reversed(DEFAULTS):
        op.drop_column("bots", name)
