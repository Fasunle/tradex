"""Realized P&L from fills, one way for every page (spec 010/012).

Average cost per bot and symbol: buy fees are part of the cost, exit fees come off the P&L. An
exit with nothing held (inconsistent data) is valued at its own price, so it realizes nothing
but its fee. ``bot_analytics``, the analytics page and the CSV export all use this walk, so
their totals agree.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from tradex_api.schemas import FillOut

ZERO = Decimal(0)


@dataclass(frozen=True, slots=True)
class Realization:
    """One exit fill against the holding's average cost at that moment."""

    fill: FillOut
    average_cost: Decimal
    pnl: Decimal
    opened_at: datetime | None  # when the holding it closes started


@dataclass(slots=True)
class _Holding:
    quantity: Decimal = ZERO
    cost: Decimal = ZERO  # includes buy fees
    opened_at: datetime | None = None


def realizations(fills: Iterable[FillOut]) -> list[Realization]:
    """Walk the fills in time order and value every exit fill."""
    holdings: dict[tuple[str, str], _Holding] = defaultdict(_Holding)
    out: list[Realization] = []
    for f in sorted(fills, key=lambda x: (x.at, x.fill_id)):
        h = holdings[(f.bot_id, f.symbol)]
        if f.side == "buy":
            if h.quantity <= 0:
                h.opened_at = f.at
            h.quantity += f.quantity
            h.cost += f.quantity * f.price + f.fee
            continue
        avg = h.cost / h.quantity if h.quantity > 0 else f.price
        out.append(Realization(f, avg, f.quantity * (f.price - avg) - f.fee, h.opened_at))
        sold = min(f.quantity, h.quantity)
        h.cost -= avg * sold
        h.quantity -= sold
        if h.quantity <= 0:
            h.opened_at = None
    return out


@dataclass(frozen=True, slots=True)
class ClosedTrade:
    """One exit order: everything it sold, at what average cost, for what P&L."""

    bot_id: str
    symbol: str
    exit_order_id: str
    opened_at: datetime | None
    closed_at: datetime
    quantity: Decimal
    average_cost: Decimal
    exit_price: Decimal  # volume-weighted over the order's fills
    fees: Decimal  # exit fees (buy fees are in the cost)
    pnl: Decimal


@dataclass(slots=True)
class _Exit:
    first: Realization
    last: Realization
    quantity: Decimal = ZERO
    cost: Decimal = ZERO
    proceeds: Decimal = ZERO
    fees: Decimal = ZERO
    pnl: Decimal = ZERO


def closed_trades(fills: Iterable[FillOut]) -> list[ClosedTrade]:
    """One trade per exit order, in the order they closed."""
    exits: dict[tuple[str, str], _Exit] = {}
    for r in realizations(fills):
        key = (r.fill.bot_id, r.fill.client_order_id)
        e = exits.setdefault(key, _Exit(first=r, last=r))
        e.last = r
        e.quantity += r.fill.quantity
        e.cost += r.fill.quantity * r.average_cost
        e.proceeds += r.fill.quantity * r.fill.price
        e.fees += r.fill.fee
        e.pnl += r.pnl
    trades = [
        ClosedTrade(
            bot_id=e.first.fill.bot_id,
            symbol=e.first.fill.symbol,
            exit_order_id=e.first.fill.client_order_id,
            opened_at=e.first.opened_at,
            closed_at=e.last.fill.at,
            quantity=e.quantity,
            average_cost=e.cost / e.quantity,
            exit_price=e.proceeds / e.quantity,
            fees=e.fees,
            pnl=e.pnl,
        )
        for e in exits.values()
    ]
    return sorted(trades, key=lambda t: (t.closed_at, t.exit_order_id))


__all__ = ["ClosedTrade", "Realization", "closed_trades", "realizations"]
