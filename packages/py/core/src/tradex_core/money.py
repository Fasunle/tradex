"""Exact money and quantity types. MONEY PATH: see ai-docs/10 §2a.

Rules enforced here:
- Floats are never accepted (``Decimal``, ``int`` or numeric strings only).
- Every ``Money`` carries a currency. Arithmetic across currencies raises.
- Rounding helpers always round toward *less risk*: smaller quantities, stops
  closer to entry, limit prices that never overpay or undersell.
"""

from __future__ import annotations

import enum
import re
from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal, InvalidOperation
from typing import Self

_CURRENCY_RE = re.compile(r"^[A-Z][A-Z0-9]{2,9}$")

type Scalar = Decimal | int


class CurrencyMismatchError(ValueError):
    """Raised when combining amounts in different currencies."""


class PositionSide(enum.StrEnum):
    """Direction of a position. Determines which way 'less risk' points."""

    LONG = "long"
    SHORT = "short"


def to_decimal(value: object, what: str) -> Decimal:
    """Validate an exact amount: ``Decimal`` (finite) or ``int``; floats and bools raise.

    Args:
        value: The candidate amount.
        what: Field name used in the error message.

    Raises:
        TypeError: float, bool or any other non-Decimal/int type.
        ValueError: NaN or infinity.
    """
    # bool is an int subclass; reject it explicitly so True never means 1 unit of money.
    if isinstance(value, bool):
        raise TypeError(f"{what} must be Decimal or int, got bool")
    if isinstance(value, float):
        raise TypeError(f"{what} must be Decimal or int, never float (precision loss)")
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError(f"{what} must be finite, got {value}")
        return value
    raise TypeError(f"{what} must be Decimal or int, got {type(value).__name__}")


def _parse_decimal(text: str, what: str) -> Decimal:
    try:
        return to_decimal(Decimal(text), what)
    except InvalidOperation as exc:
        raise ValueError(f"{what}: not a number: {text!r}") from exc


def _check_scalar(other: object) -> Decimal:
    return to_decimal(other, "scalar")


@dataclass(frozen=True, slots=True, eq=False)
class Money:
    """An exact amount in one currency (fiat or crypto ticker)."""

    amount: Decimal
    currency: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "amount", to_decimal(self.amount, "amount"))
        cur = self.currency.upper() if isinstance(self.currency, str) else ""
        if not _CURRENCY_RE.match(cur):
            raise ValueError(f"invalid currency code: {self.currency!r}")
        object.__setattr__(self, "currency", cur)

    # -- constructors -------------------------------------------------
    @classmethod
    def of(cls, amount: str, currency: str) -> Self:
        """Build from a numeric string, e.g. ``Money.of("19.99", "USD")``."""
        return cls(_parse_decimal(amount, "amount"), currency)

    @classmethod
    def zero(cls, currency: str) -> Self:
        return cls(Decimal(0), currency)

    # -- helpers ------------------------------------------------------
    def _same(self, other: object) -> Money:
        if not isinstance(other, Money):
            raise TypeError(f"expected Money, got {type(other).__name__}")
        if other.currency != self.currency:
            raise CurrencyMismatchError(f"{self.currency} vs {other.currency}")
        return other

    def is_zero(self) -> bool:
        return self.amount == 0

    def is_positive(self) -> bool:
        return self.amount > 0

    def is_negative(self) -> bool:
        return self.amount < 0

    def round_down(self, step: Decimal) -> Money:
        """Round the amount down to a multiple of ``step`` (e.g. 0.01)."""
        return Money(round_down_to_step(self.amount, step), self.currency)

    # -- arithmetic ---------------------------------------------------
    def __add__(self, other: Money) -> Money:
        return Money(self.amount + self._same(other).amount, self.currency)

    def __sub__(self, other: Money) -> Money:
        return Money(self.amount - self._same(other).amount, self.currency)

    def __neg__(self) -> Money:
        return Money(-self.amount, self.currency)

    def __abs__(self) -> Money:
        return Money(abs(self.amount), self.currency)

    def __mul__(self, factor: Scalar) -> Money:
        return Money(self.amount * _check_scalar(factor), self.currency)

    __rmul__ = __mul__

    def __truediv__(self, divisor: Scalar) -> Money:
        d = _check_scalar(divisor)
        if d == 0:
            raise ZeroDivisionError("division of Money by zero")
        return Money(self.amount / d, self.currency)

    # -- comparison ---------------------------------------------------
    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Money):
            return NotImplemented
        return self.currency == other.currency and self.amount == other.amount

    def __hash__(self) -> int:
        return hash((self.currency, self.amount.normalize()))

    def __lt__(self, other: Money) -> bool:
        return self.amount < self._same(other).amount

    def __le__(self, other: Money) -> bool:
        return self.amount <= self._same(other).amount

    def __gt__(self, other: Money) -> bool:
        return self.amount > self._same(other).amount

    def __ge__(self, other: Money) -> bool:
        return self.amount >= self._same(other).amount

    def __str__(self) -> str:
        return f"{self.amount} {self.currency}"


@dataclass(frozen=True, slots=True, order=False)
class Quantity:
    """A non-negative number of units (shares, coins, lots). Direction lives in ``PositionSide``."""

    value: Decimal

    def __post_init__(self) -> None:
        v = to_decimal(self.value, "quantity")
        if v < 0:
            raise ValueError("quantity cannot be negative; use PositionSide for direction")
        object.__setattr__(self, "value", v)

    @classmethod
    def of(cls, value: str) -> Self:
        return cls(_parse_decimal(value, "quantity"))

    def is_zero(self) -> bool:
        return self.value == 0

    def notional(self, price: Money) -> Money:
        """Quantity times price."""
        return price * self.value

    def __add__(self, other: Quantity) -> Quantity:
        if not isinstance(other, Quantity):
            raise TypeError(f"expected Quantity, got {type(other).__name__}")
        return Quantity(self.value + other.value)

    def __lt__(self, other: Quantity) -> bool:
        if not isinstance(other, Quantity):
            raise TypeError(f"expected Quantity, got {type(other).__name__}")
        return self.value < other.value

    def __str__(self) -> str:
        return str(self.value)


# ---------------------------------------------------------------------- rounding


def _check_step(step: Decimal) -> Decimal:
    s = to_decimal(step, "step")  # rejects float, bool, str and non-finite values
    if s <= 0:
        raise ValueError(f"step must be positive, got {step}")
    return s


def round_down_to_step(value: Decimal, step: Decimal) -> Decimal:
    """Largest multiple of ``step`` that is <= ``value``."""
    v = to_decimal(value, "value")
    s = _check_step(step)
    return (v / s).to_integral_value(rounding=ROUND_FLOOR) * s


def round_up_to_step(value: Decimal, step: Decimal) -> Decimal:
    """Smallest multiple of ``step`` that is >= ``value``."""
    v = to_decimal(value, "value")
    s = _check_step(step)
    return (v / s).to_integral_value(rounding=ROUND_CEILING) * s


def round_quantity(quantity: Quantity, lot_step: Decimal) -> Quantity:
    """Round a quantity to the venue's lot step. Always down: never more size than computed."""
    return Quantity(round_down_to_step(quantity.value, lot_step))


def round_stop_price(stop: Decimal, tick: Decimal, side: PositionSide) -> Decimal:
    """Round a stop to the tick size, always toward the entry (smaller loss if hit).

    Long stops sit below entry, so they round up. Short stops sit above entry, so they round down.
    """
    if side is PositionSide.LONG:
        return round_up_to_step(stop, tick)
    return round_down_to_step(stop, tick)


def round_limit_price(price: Decimal, tick: Decimal, side: PositionSide) -> Decimal:
    """Round an entry limit price so we never pay more (long) or sell for less (short)."""
    if side is PositionSide.LONG:
        return round_down_to_step(price, tick)
    return round_up_to_step(price, tick)
