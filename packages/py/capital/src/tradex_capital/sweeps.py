"""Sweep rules (doc 09 §3): how much realized profit leaves trading capital for the vault.

Rules only ever see **realized** P&L and the ledger balances: there is no input for unrealized
gains, so they can't be swept by construction.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_FLOOR, Decimal

_CENT = Decimal("0.01")


@dataclass(frozen=True, slots=True)
class DrawdownShrink:
    """If trading capital falls ``threshold`` from its peak, lower the cap to ``new_cap``."""

    threshold: Decimal
    new_cap: Decimal

    def __post_init__(self) -> None:
        if not 0 < self.threshold < 1:
            raise ValueError("threshold must be within (0, 1)")
        if self.new_cap < 0:
            raise ValueError("new_cap must be >= 0")


@dataclass(frozen=True, slots=True)
class SweepRules:
    per_trade_lock: Decimal = Decimal(0)  # share of each eligible realized profit to lock
    capital_ceiling: Decimal | None = None  # keep trading capital at most this
    high_water_mark: bool = True  # only profit above the previous realized peak is eligible
    drawdown_shrink: DrawdownShrink | None = None
    minimum_sweep: Decimal = Decimal(0)  # skip sweeps smaller than this

    def __post_init__(self) -> None:
        if not 0 <= self.per_trade_lock <= 1:
            raise ValueError("per_trade_lock must be within 0..1")
        if self.capital_ceiling is not None and self.capital_ceiling < 0:
            raise ValueError("capital_ceiling must be >= 0")
        if self.minimum_sweep < 0:
            raise ValueError("minimum_sweep must be >= 0")


@dataclass(frozen=True, slots=True)
class SweepPlan:
    """Amounts to move from trading capital to the vault, with the rule behind each."""

    lock: Decimal = Decimal(0)
    ceiling: Decimal = Decimal(0)
    shrink: Decimal = Decimal(0)

    @property
    def total(self) -> Decimal:
        return self.lock + self.ceiling + self.shrink


def floor_cents(value: Decimal) -> Decimal:
    """Sweeps round down: never lock more than the rule says."""
    return value.quantize(_CENT, rounding=ROUND_FLOOR)


def plan_after_trade(
    rules: SweepRules,
    *,
    pnl: Decimal,
    cumulative_before: Decimal,
    realized_peak: Decimal,
    trading_after_pnl: Decimal,
    trading_peak: Decimal,
) -> SweepPlan:
    """Sweeps due after one closed trade.

    Args:
        pnl: the trade's realized P&L (after fees).
        cumulative_before: cumulative realized P&L before this trade.
        realized_peak: the highest cumulative realized P&L so far (the high-water mark).
        trading_after_pnl: trading capital with this trade's P&L booked.
        trading_peak: the highest trading capital so far (for drawdown shrink).
    """
    lock = Decimal(0)
    if pnl > 0 and rules.per_trade_lock > 0:
        cumulative_after = cumulative_before + pnl
        eligible = (
            max(Decimal(0), cumulative_after - max(realized_peak, cumulative_before))
            if rules.high_water_mark
            else pnl
        )
        lock = floor_cents(eligible * rules.per_trade_lock)
    remaining = trading_after_pnl - lock
    ceiling = Decimal(0)
    if rules.capital_ceiling is not None and remaining > rules.capital_ceiling:
        ceiling = floor_cents(remaining - rules.capital_ceiling)
    remaining -= ceiling
    shrink = Decimal(0)
    rule = rules.drawdown_shrink
    if (
        rule is not None
        and trading_peak > 0
        and trading_after_pnl <= trading_peak * (1 - rule.threshold)
        and remaining > rule.new_cap
    ):
        shrink = floor_cents(remaining - rule.new_cap)
    return SweepPlan(
        *(x if x >= rules.minimum_sweep else Decimal(0) for x in (lock, ceiling, shrink))
    )
