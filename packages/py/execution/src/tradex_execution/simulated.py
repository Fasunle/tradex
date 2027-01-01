"""``SimulatedBroker``: a deterministic in-memory broker for tests, paper-offline and drills.

Limit buys fill at the limit when the price is at or below it, limit sells when at or above.
Stop-limits trigger at the stop and fill at the limit or better. Brackets attach a stop-limit to
the filled entry. Failures, rejections, partial fills and lost responses can be injected.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from tradex_core.market import AssetClass
from tradex_core.money import round_up_to_step
from tradex_execution.broker import BrokerUnavailableError, OrderRejectedError
from tradex_execution.fees import ALPACA_CRYPTO_FEES, CoinFees
from tradex_execution.model import (
    TERMINAL,
    BrokerAccount,
    BrokerOrder,
    Fill,
    KeyPermissions,
    OrderRequest,
    OrderRole,
    OrderStatus,
    OrderType,
    Side,
)
from tradex_execution.orders import bracket_leg_id


@dataclass
class _SimOrder:
    request: OrderRequest
    broker_id: str
    status: OrderStatus = OrderStatus.ACCEPTED
    filled: Decimal = Decimal(0)
    triggered: bool = False
    legs: tuple[str, ...] = ()


@dataclass
class SimulatedBroker:
    clock: Callable[[], datetime]
    cash: Decimal = Decimal(10_000)
    venue: str = "sim"
    fee_rate: Decimal = Decimal(0)
    coin_fee_rate: Decimal = Decimal(0)  # taken from the coins of a crypto buy, like Alpaca
    hidden_position: bool = False  # the account doesn't show its positions yet
    reject_stops: bool = False
    received: dict[str, Decimal] = field(default_factory=dict)  # coins per buy, after the fee
    brackets_for: frozenset[AssetClass] = frozenset({AssetClass.EQUITY})
    permissions: KeyPermissions = field(
        default_factory=lambda: KeyPermissions(True, False, "simulated key: trade + read")
    )
    max_fill: Decimal | None = None  # cap per fill event, to simulate partial fills
    fail_next: list[Exception] = field(default_factory=list)  # raised by the next calls
    lose_response: bool = False  # place the order but raise as if the response was lost
    reject_symbols: set[str] = field(default_factory=set)
    _orders: dict[str, _SimOrder] = field(default_factory=dict)
    _positions: dict[str, Decimal] = field(default_factory=dict)
    _fills: list[Fill] = field(default_factory=list)
    _last: dict[str, Decimal] = field(default_factory=dict)
    _ids: itertools.count[int] = field(default_factory=lambda: itertools.count(1))
    submit_calls: int = 0

    def _maybe_fail(self) -> None:
        if self.fail_next:
            raise self.fail_next.pop(0)

    def supports_brackets(self, asset_class: AssetClass) -> bool:
        return asset_class in self.brackets_for

    def coin_fees(self, asset_class: AssetClass) -> CoinFees | None:
        charged = self.coin_fee_rate > 0 and asset_class is AssetClass.CRYPTO
        return ALPACA_CRYPTO_FEES if charged else None

    def submit(self, request: OrderRequest) -> BrokerOrder:
        self.submit_calls += 1
        self._maybe_fail()
        existing = self._orders.get(request.client_order_id)
        if existing is not None:  # the venue deduplicates on client_order_id
            return self._view(existing)
        if request.ref.symbol in self.reject_symbols:
            raise OrderRejectedError(f"{request.ref.symbol} not tradable")
        if self.reject_stops and request.role is OrderRole.STOP:
            raise OrderRejectedError("stops are off")
        if request.side is Side.SELL:
            held = self._positions.get(request.ref.symbol, Decimal(0))
            if request.quantity > held:
                raise OrderRejectedError("insufficient position (no shorting)")
        elif request.quantity * request.limit_price > self.cash:
            raise OrderRejectedError("insufficient buying power")
        order = _SimOrder(request, f"sim-{next(self._ids)}")
        self._orders[request.client_order_id] = order
        if self.lose_response:
            self.lose_response = False
            raise BrokerUnavailableError("timeout after the order was placed")
        return self._view(order)

    def cancel(self, client_order_id: str) -> None:
        self._maybe_fail()
        order = self._orders.get(client_order_id)
        if order is not None and order.status not in TERMINAL:
            order.status = OrderStatus.CANCELED

    def get_order(self, client_order_id: str) -> BrokerOrder | None:
        self._maybe_fail()
        order = self._orders.get(client_order_id)
        return None if order is None else self._view(order)

    def open_orders(self) -> Sequence[BrokerOrder]:
        return [self._view(o) for o in self._orders.values() if o.status not in TERMINAL]

    def positions(self) -> dict[str, Decimal]:
        self._maybe_fail()
        if self.hidden_position:
            return {}
        return {s: q for s, q in self._positions.items() if q != 0}

    def account(self) -> BrokerAccount:
        self._maybe_fail()
        value = sum(
            (q * self._last.get(s, Decimal(0)) for s, q in self._positions.items()), Decimal(0)
        )
        return BrokerAccount(self.cash, self.cash + value)

    def fills(self, since: datetime) -> Sequence[Fill]:
        self._maybe_fail()
        return [f for f in self._fills if f.at >= since]

    def key_permissions(self) -> KeyPermissions:
        return self.permissions

    # -- simulation controls -------------------------------------------------------------

    def set_price(self, symbol: str, price: Decimal) -> None:
        """Move the market; working orders that cross fill (fully or up to ``max_fill``)."""
        self._last[symbol] = price
        for order in list(self._orders.values()):
            if order.status in TERMINAL or order.request.ref.symbol != symbol:
                continue
            self._try_fill(order, price)

    def expire(self, client_order_id: str) -> None:
        self._orders[client_order_id].status = OrderStatus.EXPIRED

    def deposit(self, amount: Decimal) -> None:
        """An external deposit (or a withdrawal, if negative) the bot didn't make."""
        self.cash += amount

    def force_position(self, symbol: str, quantity: Decimal) -> None:
        """Simulate a manual trade outside Tradex (reconciliation drills)."""
        self._positions[symbol] = quantity

    def _try_fill(self, order: _SimOrder, price: Decimal) -> None:
        req = order.request
        if req.order_type is OrderType.STOP_LIMIT and not order.triggered:
            if req.stop_price is None or price > req.stop_price:
                return
            order.triggered = True
        crosses = price <= req.limit_price if req.side is Side.BUY else price >= req.limit_price
        if not crosses:
            return
        qty = req.quantity - order.filled
        if self.max_fill is not None:
            qty = min(qty, self.max_fill)
        fill_price = req.limit_price
        fee = (qty * fill_price * self.fee_rate).quantize(Decimal("0.01"))
        order.filled += qty
        order.status = (
            OrderStatus.FILLED if order.filled == req.quantity else OrderStatus.PARTIALLY_FILLED
        )
        sign = 1 if req.side is Side.BUY else -1
        moved = qty
        if req.side is Side.BUY:
            fees = self.coin_fees(req.ref.asset_class)
            if fees is not None:
                moved -= round_up_to_step(qty * self.coin_fee_rate, fees.step)
            already = self.received.get(req.client_order_id, Decimal(0))
            self.received[req.client_order_id] = already + moved
        self._positions[req.ref.symbol] = (
            self._positions.get(req.ref.symbol, Decimal(0)) + sign * moved
        )
        self.cash -= sign * qty * fill_price + fee
        fill_id = f"{order.broker_id}-f{len(self._fills) + 1}"
        self._fills.append(Fill(fill_id, req.client_order_id, qty, fill_price, fee, self.clock()))
        bracket = req.attach_stop is not None and self.supports_brackets(req.ref.asset_class)
        if bracket and order.status is OrderStatus.FILLED and req.attach_stop is not None:
            self._bracket_leg(order, req.attach_stop)  # legs activate once the entry is filled

    def _bracket_leg(self, entry: _SimOrder, stop: Decimal) -> None:
        req = entry.request
        leg = OrderRequest(
            client_order_id=bracket_leg_id(req.client_order_id),
            bot_id=req.bot_id,
            ref=req.ref,
            side=Side.SELL,
            role=OrderRole.STOP,
            order_type=OrderType.STOP_LIMIT,
            quantity=req.quantity,
            limit_price=stop,
            stop_price=stop,
        )
        self._orders[leg.client_order_id] = _SimOrder(leg, f"sim-{next(self._ids)}")
        entry.legs = (leg.client_order_id,)

    def _view(self, order: _SimOrder) -> BrokerOrder:
        return BrokerOrder(
            order.request.client_order_id,
            order.broker_id,
            order.status,
            order.filled,
            legs=order.legs,
        )
