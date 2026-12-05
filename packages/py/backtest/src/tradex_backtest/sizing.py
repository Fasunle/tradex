"""Position sizing for backtests. ``RiskEngineSizer`` (risk_sizer.py) sizes like paper/live."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Protocol

from tradex_core.market import InstrumentRef, InstrumentSpec
from tradex_core.money import round_down_to_step
from tradex_quant.regime import RegimeState
from tradex_quant.series import PriceSeries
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
    # Extra context for the risk-engine sizer (filled by the simulator).
    as_of: datetime | None = None
    holdings: Mapping[InstrumentRef, tuple[Decimal, Decimal]] = field(
        default_factory=dict
    )  # ref -> (quantity, market value); pending buys count at their estimated value
    history: PriceSeries | None = None  # bars known at as_of, for volatility and liquidity
    pending_cash: Decimal = Decimal(0)  # cash already promised to pending buys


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
