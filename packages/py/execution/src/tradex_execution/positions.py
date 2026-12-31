"""What each bot holds, its stop and its P&L, from our own orders."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal

from tradex_core.market import InstrumentRef, InstrumentSpec
from tradex_execution.model import Order, OrderRole, Side
from tradex_execution.orders import tradable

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
    entries: list[Order] = field(default_factory=list)  # filled, and nothing sold since
    last_buy: Order | None = None  # filled

    @property
    def average_price(self) -> Decimal:
        return self.cost / self.bought

    @property
    def uncovered(self) -> Decimal:
        """Quantity no working sell order would sell."""
        return max(_ZERO, self.quantity - sum((o.remaining for o in self.sells), _ZERO))


def open_positions(
    orders: Iterable[Order],
    *,
    received: Callable[[Order], Decimal] = lambda order: order.held_quantity,
    specs: Mapping[InstrumentRef, InstrumentSpec] | None = None,
) -> list[OpenPosition]:
    """Every (bot, instrument) with a holding, oldest order first.

    Args:
        received: What a buy brought, e.g. ``OrderManager.received`` for only what's certain.
        specs: With these, a remainder too small to trade isn't a position. It stays in the
            quantity of the next one, but that one starts with its own stop and cost.
    """
    book: dict[tuple[str, InstrumentRef], OpenPosition] = {}
    for order in sorted(orders, key=lambda o: o.created_at):
        req = order.request
        key = (req.bot_id, req.ref)
        pos = book.setdefault(key, OpenPosition(req.bot_id, req.ref))
        if req.side is Side.SELL:
            pos.quantity -= order.filled_quantity
            if order.filled_quantity:
                pos.entries.clear()
            if order.is_open:
                pos.sells.append(order)
        else:
            if not _tradable(pos, specs):  # flat: a new position starts with this buy
                book[key] = pos = OpenPosition(req.bot_id, req.ref, pos.quantity, sells=pos.sells)
            pos.quantity += received(order)
            pos.bought += order.filled_quantity
            pos.cost += order.notional_filled
            pos.entering |= order.is_open and req.role is OrderRole.ENTRY
            if order.filled_quantity:
                pos.entries.append(order)
                pos.last_buy = order
                if req.attach_stop is not None:
                    pos.stop = max(pos.stop or _ZERO, req.attach_stop)
    return [p for p in book.values() if _tradable(p, specs)]


def _tradable(pos: OpenPosition, specs: Mapping[InstrumentRef, InstrumentSpec] | None) -> bool:
    return tradable(pos.quantity, pos.ref, specs or {})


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
        held[ref] = held.get(ref, _ZERO) + sign * order.held_quantity
    for ref, quantity in held.items():
        if quantity == 0:
            continue
        last = price(ref)
        if last is None:
            return None
        total += quantity * last
    return total


__all__ = ["OpenPosition", "PriceOf", "bot_pnl", "open_positions"]
