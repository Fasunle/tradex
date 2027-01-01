"""Fees taken in the coin, per order and fill; positions count what was received (spec 020).

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-31
"""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

EXACT = sa.Numeric(28, 10)
CHECKS = {
    "orders": "fee_quantity >= 0 AND fee_quantity <= filled_quantity"
    " AND (fee_settled OR fee_quantity = 0)",
    "fills": "fee_quantity >= 0 AND fee_quantity < quantity",
}
POSITIONS_RECEIVED = """
CREATE VIEW positions AS
SELECT o.bot_id, o.venue, o.symbol,
       SUM(CASE WHEN o.side = 'buy' THEN f.quantity - f.fee_quantity ELSE -f.quantity END) AS quantity
FROM fills f JOIN orders o ON o.client_order_id = f.client_order_id
GROUP BY o.bot_id, o.venue, o.symbol
"""
POSITIONS_FILLED = """
CREATE VIEW positions AS
SELECT o.bot_id, o.venue, o.symbol,
       SUM(CASE WHEN o.side = 'buy' THEN f.quantity ELSE -f.quantity END) AS quantity
FROM fills f JOIN orders o ON o.client_order_id = f.client_order_id
GROUP BY o.bot_id, o.venue, o.symbol
"""


def _replace_positions(view: str) -> None:
    op.execute("DROP VIEW positions")
    op.execute(view)


def upgrade() -> None:
    op.add_column(
        "orders", sa.Column("fee_settled", sa.Boolean, nullable=False, server_default=sa.false())
    )
    for table, check in CHECKS.items():
        op.add_column(table, sa.Column("fee_quantity", EXACT, nullable=False, server_default="0"))
        op.create_check_constraint(op.f(f"ck_{table}_coin_fee"), table, check)
    _replace_positions(POSITIONS_RECEIVED)


def downgrade() -> None:
    _replace_positions(POSITIONS_FILLED)
    for table in CHECKS:
        op.drop_constraint(op.f(f"ck_{table}_coin_fee"), table, type_="check")
        op.drop_column(table, "fee_quantity")
    op.drop_column("orders", "fee_settled")
