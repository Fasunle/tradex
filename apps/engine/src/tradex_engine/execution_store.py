"""Postgres persistence for execution (spec 008): orders + fills, capital ledger, transfers.

The OMS and the capital book work on ports; these classes implement them over ``tradex_db``.
- ``SqlOrderStore``: ``client_order_id`` and ``fill_id`` are unique in the database, so a bug
  that tries to record one order or fill twice fails loudly instead of doubling a position.
- ``SqlLedgerStore``: appends ``CapitalBook`` movement groups (the table is append-only by
  trigger) and rebuilds a ``Ledger`` from them on start-up.
- ``SqlTransferLog``: external deposits/withdrawals found by reconciliation.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from datetime import datetime
from decimal import Decimal
from itertools import groupby

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from tradex_capital.ledger import Account, Ledger, MovementKind, Posting
from tradex_core.market import AssetClass, InstrumentRef
from tradex_core.money import Money
from tradex_db.models import (
    CapitalLedgerEntry,
    ExternalTransferRow,
    FillRow,
    LedgerBucket,
    LedgerEntryType,
    OrderRow,
)
from tradex_execution.model import (
    TERMINAL,
    Fill,
    Order,
    OrderRequest,
    OrderRole,
    OrderStatus,
    OrderType,
    Side,
)

_OPEN = [s.value for s in OrderStatus if s not in TERMINAL]


def _request(row: OrderRow) -> OrderRequest:
    return OrderRequest(
        client_order_id=row.client_order_id,
        bot_id=row.bot_id,
        ref=InstrumentRef(row.symbol, row.venue, AssetClass(row.asset_class)),
        side=Side(row.side),
        role=OrderRole(row.role),
        order_type=OrderType(row.order_type),
        quantity=row.quantity,
        limit_price=row.limit_price,
        stop_price=row.stop_price,
        attach_stop=row.attach_stop,
        reservation_id=row.reservation_id,
    )


def _order(row: OrderRow, fill_ids: Iterable[str]) -> Order:
    return Order(
        request=_request(row),
        status=OrderStatus(row.status),
        created_at=row.created_at,
        updated_at=row.updated_at,
        filled_quantity=row.filled_quantity,
        notional_filled=row.notional_filled,
        fees=row.fees,
        fee_quantity=row.fee_quantity,
        fee_settled=row.fee_settled,
        broker_order_id=row.broker_order_id,
        fill_ids=frozenset(fill_ids),
        detail=row.detail,
    )


class SqlOrderStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def _load(
        self, session: Session, rows: Iterable[OrderRow], *, every: bool = False
    ) -> list[Order]:
        """The orders with their fill ids. ``every``: ``rows`` are all orders, so all fills are
        read at once instead of listing each order in the query."""
        rows = list(rows)
        if not rows:
            return []
        fills: dict[str, list[str]] = {}
        query = select(FillRow.client_order_id, FillRow.fill_id)
        if not every:
            query = query.where(FillRow.client_order_id.in_([r.client_order_id for r in rows]))
        for cid, fid in session.execute(query):
            fills.setdefault(cid, []).append(fid)
        return [_order(r, fills.get(r.client_order_id, ())) for r in rows]

    def get(self, client_order_id: str) -> Order | None:
        with Session(self._engine) as session:
            row = session.scalars(
                select(OrderRow).where(OrderRow.client_order_id == client_order_id)
            ).first()
            return None if row is None else self._load(session, [row])[0]

    def put(self, order: Order) -> None:
        with Session(self._engine) as session, session.begin():
            self._put(session, order)

    def _put(self, session: Session, order: Order) -> None:
        req = order.request
        values = {
            "status": order.status.value,
            "broker_order_id": order.broker_order_id,
            "filled_quantity": order.filled_quantity,
            "notional_filled": order.notional_filled,
            "fees": order.fees,
            "fee_quantity": order.fee_quantity,
            "fee_settled": order.fee_settled,
            "detail": order.detail[:500],
            "updated_at": order.updated_at,
        }
        row = session.scalars(
            select(OrderRow).where(OrderRow.client_order_id == req.client_order_id)
        ).first()
        if row is None:
            session.add(
                OrderRow(
                    client_order_id=req.client_order_id,
                    bot_id=req.bot_id,
                    symbol=req.ref.symbol,
                    venue=req.ref.venue,
                    asset_class=req.ref.asset_class.value,
                    side=req.side.value,
                    role=req.role.value,
                    order_type=req.order_type.value,
                    quantity=req.quantity,
                    limit_price=req.limit_price,
                    stop_price=req.stop_price,
                    attach_stop=req.attach_stop,
                    reservation_id=req.reservation_id,
                    created_at=order.created_at,
                    **values,
                )
            )
        else:
            for key, value in values.items():
                setattr(row, key, value)

    def open_orders(self) -> list[Order]:
        with Session(self._engine) as session:
            rows = session.scalars(
                select(OrderRow).where(OrderRow.status.in_(_OPEN)).order_by(OrderRow.id)
            )
            return self._load(session, rows)

    def orders(self) -> list[Order]:
        with Session(self._engine) as session:
            rows = session.scalars(select(OrderRow).order_by(OrderRow.id))
            return self._load(session, rows, every=True)

    def add_fill(self, fill: Fill) -> None:
        with Session(self._engine) as session, session.begin():
            seen = session.scalars(select(FillRow.id).where(FillRow.fill_id == fill.fill_id))
            if seen.first() is not None:
                return
            session.add(
                FillRow(
                    fill_id=fill.fill_id,
                    client_order_id=fill.client_order_id,
                    quantity=fill.quantity,
                    price=fill.price,
                    fee=fill.fee,
                    fee_quantity=fill.fee_quantity,
                    at=fill.at,
                )
            )

    def fills_of(self, client_order_id: str) -> list[Fill]:
        query = select(FillRow).where(FillRow.client_order_id == client_order_id)
        with Session(self._engine) as session:
            return [
                Fill(r.fill_id, r.client_order_id, r.quantity, r.price, r.fee, r.at, r.fee_quantity)
                for r in session.scalars(query.order_by(FillRow.at, FillRow.fill_id))
            ]

    def book_fee(self, order: Order, shares: Mapping[str, Decimal]) -> None:
        with Session(self._engine) as session, session.begin():
            for fill_id, fee in shares.items():
                row = session.scalars(select(FillRow).where(FillRow.fill_id == fill_id)).one()
                row.fee_quantity = fee
            self._put(session, order)


class SqlLedgerStore:
    """Capital ledger groups <-> ``capital_ledger`` rows (one row per posting)."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def last_seq(self, venue: str) -> int:
        with Session(self._engine) as session:
            query = select(func.max(CapitalLedgerEntry.seq)).where(
                CapitalLedgerEntry.venue == venue
            )
            return session.scalar(query) or 0

    def save_new(self, ledger: Ledger, venue: str) -> int:
        """Append the groups of ``venue`` not stored yet. Returns how many were written."""
        done = self.last_seq(venue)
        fresh = [g for g in ledger if g.venue == venue and g.seq > done]
        with Session(self._engine) as session, session.begin():
            for group in fresh:
                group_id = uuid.uuid4()
                for posting in group.postings:
                    session.add(
                        CapitalLedgerEntry(
                            entry_group_id=group_id,
                            entry_type=LedgerEntryType(group.kind.value),
                            bucket=LedgerBucket(posting.account.value),
                            venue=venue,
                            amount=posting.amount.amount,
                            currency=posting.amount.currency,
                            reference=group.memo[:128] or None,
                            approved_by=group.approved_by,
                            seq=group.seq,
                            occurred_at=group.at,
                        )
                    )
        return len(fresh)

    def load(self, venue: str) -> Ledger:
        """Replay every stored group of ``venue`` into a fresh ledger (re-validating each)."""
        ledger = Ledger()
        query = (
            select(CapitalLedgerEntry)
            .where(CapitalLedgerEntry.venue == venue, CapitalLedgerEntry.seq.is_not(None))
            .order_by(CapitalLedgerEntry.seq, CapitalLedgerEntry.id)
        )
        with Session(self._engine) as session:
            rows = list(session.scalars(query))
        for _, items in groupby(rows, key=lambda r: r.seq):
            group = list(items)
            first = group[0]
            ledger.post(
                MovementKind(first.entry_type.value),
                venue,
                first.occurred_at or first.created_at,  # occurred_at is set on every seq row
                [Posting(Account(r.bucket.value), Money(r.amount, r.currency)) for r in group],
                memo=first.reference or "",
                approved_by=first.approved_by,
            )
        return ledger


class SqlTransferLog:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def record(self, venue: str, amount: Decimal, currency: str, at: datetime, note: str) -> None:
        with Session(self._engine) as session, session.begin():
            session.add(
                ExternalTransferRow(
                    venue=venue, amount=amount, currency=currency, detected_at=at, note=note[:200]
                )
            )

    def all(self, venue: str) -> list[tuple[Decimal, str, datetime]]:
        query = (
            select(ExternalTransferRow)
            .where(ExternalTransferRow.venue == venue)
            .order_by(ExternalTransferRow.id)
        )
        with Session(self._engine) as session:
            return [(r.amount, r.currency, r.detected_at) for r in session.scalars(query)]
