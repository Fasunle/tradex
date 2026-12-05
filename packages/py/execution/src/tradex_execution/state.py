"""The order state machine. Broker data is the truth for fills; status only moves forward."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from tradex_execution.model import TERMINAL, Fill, Order, OrderStatus

_RANK = {
    OrderStatus.NEW: 0,
    OrderStatus.SUBMITTED: 1,
    OrderStatus.ACCEPTED: 2,
    OrderStatus.PARTIALLY_FILLED: 3,
}


class IllegalTransitionError(ValueError):
    """E.g. a filled order reported as cancelled: the books need a human."""


class OverfillError(ValueError):
    """Fills add up to more than the order quantity."""


def is_stale(order: Order, status: OrderStatus) -> bool:
    """An older status arriving late (e.g. 'accepted' after 'partially filled')."""
    if order.status in TERMINAL or status in TERMINAL:
        return False
    return _RANK[status] < _RANK[order.status]


def transition(order: Order, status: OrderStatus, at: datetime, detail: str = "") -> Order:
    if status is order.status:
        return order
    if order.status in TERMINAL:
        raise IllegalTransitionError(f"{order.client_order_id}: {order.status} -> {status}")
    if is_stale(order, status):
        raise IllegalTransitionError(f"{order.client_order_id}: {order.status} -> {status}")
    if status is OrderStatus.FILLED and order.remaining > 0:
        # 'filled' before we've seen all fills: keep the quantity truth and wait for the fills.
        status = OrderStatus.PARTIALLY_FILLED if order.filled_quantity > 0 else order.status
        if status is order.status:
            return replace(order, updated_at=at, detail=detail or order.detail)
    return replace(order, status=status, updated_at=at, detail=detail or order.detail)


def apply_fill(order: Order, fill: Fill) -> Order:
    """Add a fill. Duplicates (same fill id) are ignored; late fills after a cancel still count."""
    if fill.client_order_id != order.client_order_id:
        raise ValueError(f"fill {fill.fill_id} belongs to {fill.client_order_id}")
    if fill.fill_id in order.fill_ids:
        return order
    filled = order.filled_quantity + fill.quantity
    if filled > order.request.quantity:
        raise OverfillError(
            f"{order.client_order_id}: filled {filled} > ordered {order.request.quantity}"
        )
    if filled == order.request.quantity:
        status = OrderStatus.FILLED
    elif order.status in TERMINAL:
        status = order.status
    else:
        status = OrderStatus.PARTIALLY_FILLED
    return replace(
        order,
        status=status,
        filled_quantity=filled,
        notional_filled=order.notional_filled + fill.quantity * fill.price,
        fees=order.fees + fill.fee,
        fill_ids=order.fill_ids | {fill.fill_id},
        updated_at=fill.at,
    )
