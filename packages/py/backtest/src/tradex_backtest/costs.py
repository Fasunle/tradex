"""Trading costs: slippage against us on every fill, commission per order (Decimal)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal

from tradex_core.market import AssetClass

_BPS = Decimal(10_000)
# Amounts are kept at 10 decimal places (the database's NUMERIC(28,10)) and rounded against us,
# so cash, fees and P&L add up exactly instead of drifting at Decimal's 28th digit.
AMOUNT_STEP = Decimal("1e-10")


@dataclass(frozen=True, slots=True)
class CostModel:
    slippage_bps: Decimal = Decimal(5)
    commission_bps: Decimal = Decimal(0)
    min_commission: Decimal = Decimal(0)

    def __post_init__(self) -> None:
        for name in ("slippage_bps", "commission_bps", "min_commission"):
            value = getattr(self, name)
            if not isinstance(value, Decimal) or value < 0:
                raise ValueError(f"{name} must be a non-negative Decimal")

    def buy_price(self, reference: Decimal) -> Decimal:
        """Fill price for a buy: slippage up, rounded up (we pay a little more, never less)."""
        return (reference * (1 + self.slippage_bps / _BPS)).quantize(AMOUNT_STEP, ROUND_CEILING)

    def sell_price(self, reference: Decimal) -> Decimal:
        """Fill price for a sell: slippage down, rounded down."""
        return (reference * (1 - self.slippage_bps / _BPS)).quantize(AMOUNT_STEP, ROUND_FLOOR)

    def commission(self, notional: Decimal) -> Decimal:
        """Commission, rounded up."""
        fee = max(abs(notional) * self.commission_bps / _BPS, self.min_commission)
        return fee.quantize(AMOUNT_STEP, ROUND_CEILING)


# Conservative defaults: Alpaca stocks are commission-free; crypto taker fees ~0.15-0.25%.
DEFAULT_COSTS: dict[AssetClass, CostModel] = {
    AssetClass.EQUITY: CostModel(slippage_bps=Decimal(5)),
    AssetClass.CRYPTO: CostModel(slippage_bps=Decimal(10), commission_bps=Decimal(25)),
    AssetClass.FX: CostModel(slippage_bps=Decimal(2)),
}
