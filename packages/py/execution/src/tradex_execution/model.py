"""Order domain types. Amounts are ``Decimal`` only (doc 10 §2a); long-only, no margin."""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from tradex_core.market import InstrumentRef


class Side(enum.StrEnum):
    BUY = "buy"
    SELL = "sell"


class OrderType(enum.StrEnum):
    LIMIT = "limit"
    STOP_LIMIT = "stop_limit"  # protective stop: triggers at stop_price, sells no lower than limit


class OrderRole(enum.StrEnum):
    ENTRY = "entry"
    EXIT = "exit"
    STOP = "stop"  # protective stop placed by the OMS (venues without brackets)


class OrderStatus(enum.StrEnum):
    NEW = "new"
    SUBMITTED = "submitted"
    ACCEPTED = "accepted"
    PARTIALLY_FILLED = "partially_filled"
    FILLED = "filled"
    CANCELED = "canceled"
    REJECTED = "rejected"
    EXPIRED = "expired"


TERMINAL = frozenset(
    {OrderStatus.FILLED, OrderStatus.CANCELED, OrderStatus.REJECTED, OrderStatus.EXPIRED}
)


@dataclass(frozen=True, slots=True)
class OrderRequest:
    client_order_id: str
    bot_id: str
    ref: InstrumentRef
    side: Side
    role: OrderRole
    order_type: OrderType
    quantity: Decimal
    limit_price: Decimal
    stop_price: Decimal | None = None  # trigger for STOP_LIMIT orders
    attach_stop: Decimal | None = None  # protective stop for an entry (bracket or OMS-placed)
    reservation_id: str | None = None

    def __post_init__(self) -> None:
        for name in ("quantity", "limit_price"):
            value = getattr(self, name)
            if not isinstance(value, Decimal) or not value.is_finite() or value <= 0:
                raise ValueError(f"{name} must be a positive Decimal, got {value!r}")
        if self.order_type is OrderType.STOP_LIMIT and self.stop_price is None:
            raise ValueError("a stop-limit order needs a stop price")
        if self.role is OrderRole.ENTRY:
            if self.side is not Side.BUY:
                raise ValueError("entries are buys (long-only)")
            if self.reservation_id is None:
                raise ValueError("an entry needs a risk-gate reservation")
        elif self.side is not Side.SELL:
            raise ValueError("exits and stops are sells (long-only)")


@dataclass(frozen=True, slots=True)
class Fill:
    fill_id: str
    client_order_id: str
    quantity: Decimal
    price: Decimal
    fee: Decimal  # in cash
    at: datetime
    fee_quantity: Decimal = Decimal(0)  # taken in the coin; booked after the fill (spec 020)

    def __post_init__(self) -> None:
        if self.quantity <= 0 or self.price <= 0 or self.fee < 0:
            raise ValueError("fill quantity and price must be > 0 and fee >= 0")
        if not 0 <= self.fee_quantity < self.quantity:
            raise ValueError("a fee in the coin must be >= 0 and less than the fill")


@dataclass(frozen=True, slots=True)
class Order:
    request: OrderRequest
    status: OrderStatus
    created_at: datetime
    updated_at: datetime
    filled_quantity: Decimal = Decimal(0)
    notional_filled: Decimal = Decimal(0)
    fees: Decimal = Decimal(0)  # in cash
    fee_quantity: Decimal = Decimal(0)  # taken in the coin (spec 020)
    fee_settled: bool = False  # that fee is known; it can be 0 for a very small buy
    broker_order_id: str | None = None
    fill_ids: frozenset[str] = field(default_factory=frozenset)
    detail: str = ""

    @property
    def client_order_id(self) -> str:
        return self.request.client_order_id

    @property
    def remaining(self) -> Decimal:
        return self.request.quantity - self.filled_quantity

    @property
    def held_quantity(self) -> Decimal:
        """What the fills really added to (or took from) the account."""
        return self.filled_quantity - self.fee_quantity

    @property
    def average_price(self) -> Decimal | None:
        if self.filled_quantity == 0:
            return None
        return self.notional_filled / self.filled_quantity

    @property
    def is_open(self) -> bool:
        return self.status not in TERMINAL


@dataclass(frozen=True, slots=True)
class BrokerOrder:
    """The broker's view of one order."""

    client_order_id: str
    broker_order_id: str
    status: OrderStatus
    filled_quantity: Decimal = Decimal(0)
    detail: str = ""
    legs: tuple[str, ...] = ()  # client ids of bracket legs (protective stop) the broker created


@dataclass(frozen=True, slots=True)
class BrokerAccount:
    cash: Decimal
    equity: Decimal
    currency: str = "USD"


@dataclass(frozen=True, slots=True)
class KeyPermissions:
    can_trade: bool
    can_withdraw: bool | None  # None = couldn't be determined
    detail: str
