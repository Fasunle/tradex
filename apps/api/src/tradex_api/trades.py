"""Realized P&L from fills, one way for every page (spec 010/012).

Average cost per bot and symbol: buy fees are part of the cost, exit fees come off the P&L. A fee
taken in the coin (spec 020) leaves fewer coins for the same money, so it is in the cost too. An
exit with nothing held (inconsistent data) is valued at its own price, so it realizes nothing
but its fee. ``bot_analytics``, the analytics page and the CSV export all use this walk, so
their totals agree.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from tradex_api.schemas import FillOut
from tradex_core.market import InstrumentSpec

ZERO = Decimal(0)
Rules = Mapping[str, InstrumentSpec]  # trading rules by symbol


@dataclass(frozen=True, slots=True)
class Realization:
    """One exit fill against the holding's average cost at that moment."""

    fill: FillOut
    average_cost: Decimal
    pnl: Decimal
    opened_at: datetime | None  # when the holding it closes started


@dataclass(slots=True)
class _Holding:
    spec: InstrumentSpec | None
    quantity: Decimal = ZERO
    cost: Decimal = ZERO  # includes buy fees
    opened_at: datetime | None = None

    def buy(self, f: FillOut) -> None:
        if self.closed:
            self.opened_at = f.at
        self.quantity += f.quantity - f.fee_quantity
        self.cost += f.quantity * f.price + f.fee

    def sell(self, quantity: Decimal) -> Decimal | None:
        """Take out up to ``quantity``; the average cost, or None if nothing was held."""
        if self.quantity <= 0:
            return None
        average = self.cost / self.quantity
        sold = min(quantity, self.quantity)
        self.cost -= average * sold
        self.quantity -= sold
        return average

    @property
    def closed(self) -> bool:
        """Nothing is left that the venue would sell, the same rule as the engine's. A remainder
        keeps its cost, so no money goes missing; the next buy starts a new clock."""
        left = self.quantity if self.spec is None else self.spec.sellable(self.quantity)
        return left <= 0


def _holding(book: dict[tuple[str, str], _Holding], f: FillOut, rules: Rules) -> _Holding:
    return book.setdefault((f.bot_id, f.symbol), _Holding(rules.get(f.symbol)))


def realizations(fills: Iterable[FillOut], rules: Rules | None = None) -> list[Realization]:
    """Walk the fills in time order and value every exit fill. ``rules`` only decide
    ``opened_at``; the P&L doesn't depend on them."""
    holdings: dict[tuple[str, str], _Holding] = {}
    out: list[Realization] = []
    for f in sorted(fills, key=lambda x: (x.at, x.fill_id)):
        h = _holding(holdings, f, rules or {})
        if f.side == "buy":
            h.buy(f)
            continue
        average = h.sell(f.quantity)
        cost = f.price if average is None else average
        opened = None if average is None else h.opened_at
        out.append(Realization(f, cost, f.quantity * (f.price - cost) - f.fee, opened))
    return out


def opened_at(fills: Iterable[FillOut], rules: Rules) -> dict[tuple[str, str], datetime]:
    """When each bot's current holding of a symbol started, by (bot, symbol)."""
    holdings: dict[tuple[str, str], _Holding] = {}
    for f in sorted(fills, key=lambda x: (x.at, x.fill_id)):
        h = _holding(holdings, f, rules)
        if f.side == "buy":
            h.buy(f)
        else:
            h.sell(f.quantity)
    return {k: h.opened_at for k, h in holdings.items() if h.opened_at and not h.closed}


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


def closed_trades(fills: Iterable[FillOut], rules: Rules) -> list[ClosedTrade]:
    """One trade per exit order, in the order they closed."""
    exits: dict[tuple[str, str], _Exit] = {}
    for r in realizations(fills, rules):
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


__all__ = ["ClosedTrade", "Realization", "Rules", "closed_trades", "opened_at", "realizations"]
