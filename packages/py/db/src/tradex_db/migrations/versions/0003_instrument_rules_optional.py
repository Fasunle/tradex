"""Instrument trading rules optional (NULL = unknown = not tradable) + min_qty (spec 002 change 1).

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

QUANTITY = sa.Numeric(28, 10)


def upgrade() -> None:
    op.alter_column("instruments", "tick_size", existing_type=QUANTITY, nullable=True)
    op.alter_column("instruments", "lot_step", existing_type=QUANTITY, nullable=True)
    op.add_column("instruments", sa.Column("min_qty", QUANTITY, nullable=True))
    op.create_check_constraint("ck_instruments_min_qty_positive", "instruments", "min_qty > 0")


def downgrade() -> None:
    op.drop_constraint("ck_instruments_min_qty_positive", "instruments", type_="check")
    op.drop_column("instruments", "min_qty")
    # Fails if any instrument has no rules yet: better than silently deleting data-only rows.
    op.alter_column("instruments", "lot_step", existing_type=QUANTITY, nullable=False)
    op.alter_column("instruments", "tick_size", existing_type=QUANTITY, nullable=False)
