"""Fees a venue takes in the coin you buy (spec 020, money path).

Alpaca's fills don't mention the fee, and its own record of it comes at the end of the day without
an order id. So the fee is measured, our quantity of the coin minus the account's, and accepted
only if it equals the published fee on exactly those fills. Any other difference isn't a fee: it
returns ``None`` and reconciliation halts new entries.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_EVEN, Decimal
from typing import Final

from tradex_core.money import round_down_to_step
from tradex_execution.model import Fill

_ZERO: Final = Decimal(0)

Shares = dict[str, Decimal]  # fill id -> fee in the coin


@dataclass(frozen=True, slots=True)
class CoinFees:
    taker: Decimal  # the highest rate
    maker: Decimal
    step: Decimal  # the smallest unit the venue books, a power of ten


# Tier 1 (30-day volume up to $100,000): https://docs.alpaca.markets/docs/crypto-fees
# A lower tier's fee doesn't match, so it halts entries until it's added here.
ALPACA_CRYPTO_FEES: Final = CoinFees(
    taker=Decimal("0.0025"), maker=Decimal("0.0015"), step=Decimal("0.000000001")
)


def after_fee(quantity: Decimal, fills: int, fees: CoinFees) -> Decimal:
    """The least that can be left of a buy: the highest fee, rounded against us on every fill."""
    least = round_down_to_step(quantity * (1 - fees.taker), fees.step) - (fills - 1) * fees.step
    return max(_ZERO, least)


def match_fees(fills: Iterable[Fill], taken: Decimal, fees: CoinFees) -> Shares | None:
    """Split ``taken`` over the fills of one order if the published fee explains it, else None.

    An order first takes what the book offers (taker), then rests (maker), so with n fills it can
    have paid n + 1 different fees. A fee of 0 is accepted only if the published one rounds to 0.
    """
    if taken < 0:
        return None
    ordered = sorted(fills, key=lambda f: (f.at, f.fill_id))
    for takers in range(len(ordered), -1, -1):
        exact = [
            f.quantity * (fees.taker if i < takers else fees.maker) for i, f in enumerate(ordered)
        ]
        if _explains(exact, taken, fees.step):
            return _split(ordered, exact, taken, fees.step)
    return None


def _explains(exact: Sequence[Decimal], taken: Decimal, step: Decimal) -> bool:
    """True if ``taken`` is this fee in whole steps: rounded once, or on every fill in the same
    direction. We don't know which one Alpaca does; nothing else is accepted."""
    if abs(taken - sum(exact, _ZERO)) < step:
        return True
    return any(
        taken == sum((fee.quantize(step, rounding) for fee in exact), _ZERO)
        for rounding in (ROUND_FLOOR, ROUND_HALF_EVEN, ROUND_CEILING)
    )


def _split(
    fills: Sequence[Fill], exact: Sequence[Decimal], taken: Decimal, step: Decimal
) -> Shares | None:
    """Whole steps per fill that add up to exactly ``taken``; the largest fill gets the rest."""
    shares = {f.fill_id: round_down_to_step(fee, step) for f, fee in zip(fills, exact, strict=True)}
    largest = max(fills, key=lambda f: f.quantity)
    shares[largest.fill_id] += taken - sum(shares.values(), _ZERO)
    if any(not 0 <= shares[f.fill_id] < f.quantity for f in fills):
        return None
    return shares


__all__ = ["ALPACA_CRYPTO_FEES", "CoinFees", "Shares", "after_fee", "match_fees"]
