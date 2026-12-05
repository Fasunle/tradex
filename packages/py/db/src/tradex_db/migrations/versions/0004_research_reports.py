"""Research reports (spec 007).

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

EXACT = sa.Numeric(28, 10)


def upgrade() -> None:
    op.create_table(
        "research_reports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("model", sa.String(length=64), nullable=False),
        sa.Column("verdict", sa.String(length=16), nullable=False),
        sa.Column("conviction", sa.Integer(), nullable=False),
        sa.Column("horizon_days", sa.Integer(), nullable=False),
        sa.Column("entry_price", EXACT, nullable=True),
        sa.Column("cost_usd", EXACT, nullable=False),
        sa.Column("unverified_sources", sa.Integer(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "conviction BETWEEN 1 AND 5", name=op.f("ck_research_reports_conviction_range")
        ),
        sa.CheckConstraint("cost_usd >= 0", name=op.f("ck_research_reports_cost_non_negative")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_research_reports")),
    )
    op.create_index(op.f("ix_research_reports_symbol"), "research_reports", ["symbol"])
    op.create_index(op.f("ix_research_reports_as_of"), "research_reports", ["as_of"])


def downgrade() -> None:
    op.drop_index(op.f("ix_research_reports_as_of"), table_name="research_reports")
    op.drop_index(op.f("ix_research_reports_symbol"), table_name="research_reports")
    op.drop_table("research_reports")
