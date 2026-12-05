"""Position sizing for backtests. The Day 4 risk engine implements the same ``Sizer`` protocol."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from tradex_core.market import InstrumentSpec
from tradex_core.money import round_down_to_step
from tradex_quant.regime import RegimeState
from tradex_quant.strategy import Signal


@dataclass(frozen=True, slots=True)
class SizingInput:
    signal: Signal
    price: Decimal  # latest known price (estimate; the fill comes later)
    equity: Decimal
    cash: Decimal
    open_positions: int
    regime: RegimeState
    spec: InstrumentSpec


class Sizer(Protocol):
    def size(self, request: SizingInput) -> Decimal:
        """Quantity to buy; 0 means skip. Must already respect the lot step."""
        ...


@dataclass(frozen=True, slots=True)
class EqualWeightSizer:
    """Each position gets ``1 / max_positions`` of equity, scaled by the regime multiplier."""

    max_positions: int = 5

    def __post_init__(self) -> None:
        if self.max_positions < 1:
            raise ValueError("max_positions must be >= 1")

    def size(self, request: SizingInput) -> Decimal:
        if request.open_positions >= self.max_positions or request.price <= 0:
            return Decimal(0)
        multiplier = Decimal(str(request.regime.exposure_multiplier))
        target = request.equity / self.max_positions * multiplier
        budget = min(target, request.cash)
        if budget <= 0:
            return Decimal(0)
        return round_down_to_step(budget / request.price, request.spec.lot_step)
