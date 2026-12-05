"""Orders, fills, external transfers; capital_ledger gets seq + occurred_at (spec 008).

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

EXACT = sa.Numeric(28, 10)
TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "orders",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("client_order_id", sa.String(64), nullable=False),
        sa.Column("bot_id", sa.String(64), nullable=False),
        sa.Column("symbol", sa.String(32), nullable=False),
        sa.Column("venue", sa.String(32), nullable=False),
        sa.Column("asset_class", sa.String(16), nullable=False),
        sa.Column("side", sa.String(8), nullable=False),
        sa.Column("role", sa.String(8), nullable=False),
        sa.Column("order_type", sa.String(16), nullable=False),
        sa.Column("quantity", EXACT, nullable=False),
        sa.Column("limit_price", EXACT, nullable=False),
        sa.Column("stop_price", EXACT, nullable=True),
        sa.Column("attach_stop", EXACT, nullable=True),
        sa.Column("reservation_id", sa.String(64), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("broker_order_id", sa.String(64), nullable=True),
        sa.Column("filled_quantity", EXACT, nullable=False),
        sa.Column("notional_filled", EXACT, nullable=False),
        sa.Column("fees", EXACT, nullable=False),
        sa.Column("detail", sa.String(500), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_orders")),
        sa.UniqueConstraint("client_order_id", name=op.f("uq_orders_client_order_id")),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_orders_quantity_positive")),
        sa.CheckConstraint(
            "filled_quantity >= 0 AND filled_quantity <= quantity",
            name=op.f("ck_orders_filled_within_quantity"),
        ),
    )
    op.create_index(op.f("ix_orders_bot_id"), "orders", ["bot_id"])
    op.create_index(op.f("ix_orders_status"), "orders", ["status"])
    op.create_table(
        "fills",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("fill_id", sa.String(64), nullable=False),
        sa.Column("client_order_id", sa.String(64), nullable=False),
        sa.Column("quantity", EXACT, nullable=False),
        sa.Column("price", EXACT, nullable=False),
        sa.Column("fee", EXACT, nullable=False),
        sa.Column("at", TS, nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fills")),
        sa.UniqueConstraint("fill_id", name=op.f("uq_fills_fill_id")),
        sa.ForeignKeyConstraint(
            ["client_order_id"],
            ["orders.client_order_id"],
            name=op.f("fk_fills_client_order_id_orders"),
        ),
        sa.CheckConstraint("quantity > 0 AND price > 0 AND fee >= 0", name=op.f("ck_fills_sane")),
    )
    op.create_index(op.f("ix_fills_client_order_id"), "fills", ["client_order_id"])
    op.create_table(
        "external_transfers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("venue", sa.String(32), nullable=False),
        sa.Column("amount", EXACT, nullable=False),
        sa.Column("currency", sa.String(10), nullable=False),
        sa.Column("detected_at", TS, nullable=False),
        sa.Column("note", sa.String(200), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_external_transfers")),
        sa.CheckConstraint("amount <> 0", name=op.f("ck_external_transfers_amount_non_zero")),
    )
    # Positions derived from fills (long-only: buys add, sells subtract).
    op.execute(
        """
        CREATE VIEW positions AS
        SELECT o.bot_id, o.venue, o.symbol,
               SUM(CASE WHEN o.side = 'buy' THEN f.quantity ELSE -f.quantity END) AS quantity
        FROM fills f JOIN orders o ON o.client_order_id = f.client_order_id
        GROUP BY o.bot_id, o.venue, o.symbol
        """
    )
    # ALTER TABLE on capital_ledger is allowed: the append-only trigger blocks row UPDATE/DELETE.
    op.add_column("capital_ledger", sa.Column("seq", sa.Integer(), nullable=True))
    op.add_column("capital_ledger", sa.Column("occurred_at", TS, nullable=True))
    op.create_index(
        "ix_capital_ledger_venue_seq",
        "capital_ledger",
        ["venue", "seq", "bucket", "currency"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_capital_ledger_venue_seq", table_name="capital_ledger")
    op.drop_column("capital_ledger", "occurred_at")
    op.drop_column("capital_ledger", "seq")
    op.execute("DROP VIEW positions")
    op.drop_table("external_transfers")
    op.drop_index(op.f("ix_fills_client_order_id"), table_name="fills")
    op.drop_table("fills")
    op.drop_index(op.f("ix_orders_status"), table_name="orders")
    op.drop_index(op.f("ix_orders_bot_id"), table_name="orders")
    op.drop_table("orders")
