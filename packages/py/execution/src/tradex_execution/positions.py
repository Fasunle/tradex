"""What each bot holds, its stop and its P&L, from our own orders."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal

from tradex_core.market import InstrumentRef
from tradex_execution.model import Order, OrderRole, Side

_ZERO = Decimal(0)
PriceOf = Callable[[InstrumentRef], Decimal | None]


@dataclass(slots=True)
class OpenPosition:
    bot_id: str
    ref: InstrumentRef
    quantity: Decimal = _ZERO
    cost: Decimal = _ZERO  # of the buys since the bot last held nothing
    bought: Decimal = _ZERO
    stop: Decimal | None = None  # the highest stop of those buys: a stop never moves down
    entering: bool = False  # an entry is still filling
    sells: list[Order] = field(default_factory=list)  # working stops and exits

    @property
    def average_price(self) -> Decimal:
        return self.cost / self.bought

    @property
    def uncovered(self) -> Decimal:
        """Quantity no working sell order would sell."""
        return max(_ZERO, self.quantity - sum((o.remaining for o in self.sells), _ZERO))


def open_positions(orders: Iterable[Order]) -> list[OpenPosition]:
    """Every (bot, instrument) with a positive holding, oldest order first."""
    book: dict[tuple[str, InstrumentRef], OpenPosition] = {}
    for order in sorted(orders, key=lambda o: o.created_at):
        req = order.request
        key = (req.bot_id, req.ref)
        pos = book.setdefault(key, OpenPosition(req.bot_id, req.ref))
        if req.side is Side.SELL:
            pos.quantity -= order.filled_quantity
            if order.is_open:
                pos.sells.append(order)
        else:
            if pos.quantity <= 0:  # flat: a new position starts with this buy
                book[key] = pos = OpenPosition(req.bot_id, req.ref, pos.quantity, sells=pos.sells)
            pos.quantity += order.filled_quantity
            pos.bought += order.filled_quantity
            pos.cost += order.notional_filled
            pos.entering |= order.is_open and req.role is OrderRole.ENTRY
            if order.filled_quantity and req.attach_stop is not None:
                pos.stop = max(pos.stop or _ZERO, req.attach_stop)
    return [p for p in book.values() if p.quantity > 0]


def bot_pnl(orders: Iterable[Order], bot_id: str, price: PriceOf) -> Decimal | None:
    """Everything the bot made so far: cash its fills moved plus what it holds at ``price``.
    None if a price is missing."""
    total = _ZERO
    held: dict[InstrumentRef, Decimal] = {}
    for order in orders:
        if order.request.bot_id != bot_id:
            continue
        sign = 1 if order.request.side is Side.BUY else -1
        total -= sign * order.notional_filled + order.fees
        ref = order.request.ref
        held[ref] = held.get(ref, _ZERO) + sign * order.filled_quantity
    for ref, quantity in held.items():
        if quantity == 0:
            continue
        last = price(ref)
        if last is None:
            return None
        total += quantity * last
    return total


__all__ = ["OpenPosition", "PriceOf", "bot_pnl", "open_positions"]
