"""Portfolio snapshot for the risk gate, from our own orders (per bot) and the broker account."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal

from tradex_core.market import InstrumentRef, InstrumentSpec
from tradex_execution.model import Order, OrderRole, Side
from tradex_execution.orders import tradable
from tradex_risk.model import Holding, Portfolio


@dataclass(frozen=True, slots=True)
class EquityMarks:
    """Reference equities the breakers compare against (kept by the engine)."""

    peak: Decimal
    day_start: Decimal
    week_start: Decimal


def holdings(orders: Iterable[Order]) -> dict[tuple[str, InstrumentRef], Decimal]:
    """Quantity held per (bot, instrument) from its fills, less fees taken in the coin."""
    out: dict[tuple[str, InstrumentRef], Decimal] = {}
    for order in orders:
        key = (order.request.bot_id, order.request.ref)
        sign = 1 if order.request.side is Side.BUY else -1
        out[key] = out.get(key, Decimal(0)) + sign * order.held_quantity
    return {k: q for k, q in out.items() if q != 0}


def snapshot(
    orders: Iterable[Order],
    *,
    cash: Decimal,
    prices: Mapping[InstrumentRef, Decimal],
    trading_capital: Decimal,
    marks: EquityMarks,
    specs: Mapping[InstrumentRef, InstrumentSpec],
    orders_today: int = 0,
) -> Portfolio:
    orders = list(orders)
    held = holdings(orders)
    rows = tuple(
        Holding(
            bot,
            ref,
            qty,
            qty * prices.get(ref, Decimal(0)),
            tradable=tradable(qty, ref, specs),
        )
        for (bot, ref), qty in sorted(held.items(), key=lambda kv: (kv[0][0], kv[0][1].symbol))
    )
    equity = cash + sum((h.market_value for h in rows), Decimal(0))
    working = frozenset(
        o.request.ref for o in orders if o.is_open and o.request.role is OrderRole.ENTRY
    )
    return Portfolio(
        equity=equity,
        cash=cash,
        trading_capital=trading_capital,
        peak_equity=max(marks.peak, equity),
        day_start_equity=marks.day_start,
        week_start_equity=marks.week_start,
        holdings=rows,
        open_order_refs=working,
        orders_today=orders_today,
    )
