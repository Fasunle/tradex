"""Hard caps and risk profiles (doc 04 §2).

The hard caps are code constants. A profile, whether a preset or your own custom one, is
validated against them: a value above a cap is **rejected**, never clipped silently, so a typo in
the dashboard can't quietly turn into a different limit.

All limits are fractions (``Decimal("0.01")`` = 1%) of risk capital unless noted.
"""

from __future__ import annotations

import enum
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, replace
from decimal import Decimal
from types import MappingProxyType
from typing import Final

from tradex_core.market import AssetClass


class ProfileError(ValueError):
    """A risk profile breaks a hard cap or is inconsistent."""


@dataclass(frozen=True, slots=True)
class HardCaps:
    """The last column of doc 04 §2. Immutable; nothing at runtime can raise these."""

    risk_per_trade: Decimal = Decimal("0.02")
    max_position: Decimal = Decimal("0.25")
    max_cluster: Decimal = Decimal("0.50")
    max_crypto: Decimal = Decimal("0.30")
    max_gross: Decimal = Decimal("1.00")  # no leverage in v1
    max_open_positions: int = 25
    daily_loss: Decimal = Decimal("0.05")
    weekly_loss: Decimal = Decimal("0.10")
    kill_drawdown: Decimal = Decimal("0.30")
    vol_target: Decimal = Decimal("0.25")
    max_adv_fraction: Decimal = Decimal("0.01")  # an order is at most 1% of 20-day dollar volume
    # Ceilings for a bot's own loss limits (spec 015). Its risk per trade uses the one above.
    bot_stop_loss: Decimal = Decimal("0.10")
    bot_daily_loss: Decimal = Decimal("0.05")
    bot_max_loss: Decimal = Decimal("0.30")


HARD_CAPS: Final = HardCaps()


class LossLimitError(ValueError):
    """A bot's loss limit is not a positive fraction within its ceiling."""


@dataclass(frozen=True, slots=True)
class LossLimits:
    """How much one bot may lose (spec 015). Fractions; every value sits within ``HARD_CAPS``.

    They only ever tighten: the account's own limits and breakers still apply on top.
    """

    stop_loss: Decimal = Decimal("0.01")  # price drop from the entry that sells the position
    risk_per_trade: Decimal = Decimal("0.005")  # of the allocation, lost if the stop is hit
    daily_loss: Decimal = Decimal("0.02")  # of the allocation, in one UTC day
    max_loss: Decimal = Decimal("0.10")  # of the allocation, from the bot's highest value

    def __post_init__(self) -> None:
        for name, cap in LOSS_CEILINGS.items():
            value = getattr(self, name)
            if not (value.is_finite() and 0 < value <= cap):
                raise LossLimitError(f"{name} must be above 0 and at most {cap}, got {value}")

    def looser_than(self, other: LossLimits) -> bool:
        """True if any limit allows a bigger loss than ``other`` does (needs a code)."""
        return any(getattr(self, name) > getattr(other, name) for name in LOSS_CEILINGS)


LOSS_CEILINGS: Final[Mapping[str, Decimal]] = MappingProxyType(
    {
        "stop_loss": HARD_CAPS.bot_stop_loss,
        "risk_per_trade": HARD_CAPS.risk_per_trade,
        "daily_loss": HARD_CAPS.bot_daily_loss,
        "max_loss": HARD_CAPS.bot_max_loss,
    }
)


class RiskLevel(enum.StrEnum):
    CONSERVATIVE = "conservative"
    MODERATE = "moderate"
    AGGRESSIVE = "aggressive"


@dataclass(frozen=True, slots=True)
class RiskProfile:
    """Your limits. Every value must sit within ``HARD_CAPS``; see ``validate``."""

    risk_per_trade: Decimal
    max_position: Decimal
    max_cluster: Decimal
    max_crypto: Decimal
    max_gross: Decimal
    max_open_positions: int
    daily_loss: Decimal
    weekly_loss: Decimal
    cut_drawdown: Decimal  # drawdown from peak at which sizes are halved
    kill_drawdown: Decimal  # drawdown from peak at which everything is flattened and halted
    vol_target: Decimal  # annualized
    # Pre-trade check settings (doc 04 §4).
    max_data_age_seconds: int = 2 * 24 * 3600
    price_band: Decimal = Decimal("0.05")  # the entry estimate must be within ±5% of the last price
    min_price: Decimal = Decimal("1")
    max_orders_per_day: int = 20
    max_errors: int = 5
    allowed_asset_classes: frozenset[AssetClass] = field(
        default_factory=lambda: frozenset({AssetClass.EQUITY, AssetClass.CRYPTO})
    )
    exclusions: frozenset[str] = frozenset()  # symbols, upper case

    def __post_init__(self) -> None:
        self.validate()

    def validate(self, caps: HardCaps = HARD_CAPS) -> None:
        """Raise ``ProfileError`` if any value is out of range. Never adjusts a value."""
        capped = {
            "risk_per_trade": caps.risk_per_trade,
            "max_position": caps.max_position,
            "max_cluster": caps.max_cluster,
            "max_crypto": caps.max_crypto,
            "max_gross": caps.max_gross,
            "daily_loss": caps.daily_loss,
            "weekly_loss": caps.weekly_loss,
            "kill_drawdown": caps.kill_drawdown,
            "vol_target": caps.vol_target,
        }
        for f in fields(self):
            value = getattr(self, f.name)
            if isinstance(value, Decimal) and not (value.is_finite() and value >= 0):
                raise ProfileError(f"{f.name} must be a finite, non-negative number")
        for name, cap in capped.items():
            value = getattr(self, name)
            if not 0 < value <= cap:
                raise ProfileError(f"{name}={value} must be within (0, {cap}] (hard cap)")
        if not 1 <= self.max_open_positions <= caps.max_open_positions:
            raise ProfileError(
                f"max_open_positions={self.max_open_positions} must be within "
                f"[1, {caps.max_open_positions}] (hard cap)"
            )
        if not 0 < self.cut_drawdown < self.kill_drawdown:
            raise ProfileError("cut_drawdown must be positive and below kill_drawdown")
        if self.daily_loss > self.weekly_loss:
            raise ProfileError("daily_loss cannot exceed weekly_loss")
        if self.max_position > self.max_gross or self.max_cluster > self.max_gross:
            raise ProfileError("max_position and max_cluster cannot exceed max_gross")
        if self.max_data_age_seconds <= 0 or self.max_orders_per_day < 1 or self.max_errors < 1:
            raise ProfileError("max_data_age_seconds, max_orders_per_day, max_errors must be >= 1")
        if not 0 < self.price_band < 1:
            raise ProfileError("price_band must be within (0, 1)")
        if AssetClass.FX in self.allowed_asset_classes:
            raise ProfileError("FX is not supported in v1")


PRESETS: Final[dict[RiskLevel, RiskProfile]] = {
    RiskLevel.CONSERVATIVE: RiskProfile(
        risk_per_trade=Decimal("0.005"),
        max_position=Decimal("0.10"),
        max_cluster=Decimal("0.25"),
        max_crypto=Decimal("0.05"),
        max_gross=Decimal("0.80"),
        max_open_positions=8,
        daily_loss=Decimal("0.015"),
        weekly_loss=Decimal("0.03"),
        cut_drawdown=Decimal("0.06"),
        kill_drawdown=Decimal("0.10"),
        vol_target=Decimal("0.08"),
    ),
    RiskLevel.MODERATE: RiskProfile(
        risk_per_trade=Decimal("0.01"),
        max_position=Decimal("0.15"),
        max_cluster=Decimal("0.35"),
        max_crypto=Decimal("0.10"),
        max_gross=Decimal("1.00"),
        max_open_positions=12,
        daily_loss=Decimal("0.025"),
        weekly_loss=Decimal("0.05"),
        cut_drawdown=Decimal("0.10"),
        kill_drawdown=Decimal("0.15"),
        vol_target=Decimal("0.12"),
    ),
    RiskLevel.AGGRESSIVE: RiskProfile(
        risk_per_trade=Decimal("0.015"),
        max_position=Decimal("0.20"),
        max_cluster=Decimal("0.45"),
        max_crypto=Decimal("0.20"),
        max_gross=Decimal("1.00"),
        max_open_positions=15,
        daily_loss=Decimal("0.035"),
        weekly_loss=Decimal("0.07"),
        cut_drawdown=Decimal("0.15"),
        kill_drawdown=Decimal("0.22"),
        vol_target=Decimal("0.18"),
    ),
}

KILL_SAFETY_MARGIN: Final = Decimal("0.8")  # the kill switch fires at 80% of your stated tolerance


def profile_from_goals(level: RiskLevel, max_drawdown: Decimal, **overrides: object) -> RiskProfile:
    """Your risk level + the drawdown you can stomach → a validated profile.

    The kill-switch drawdown is ``min(preset, 80% of your max drawdown, hard cap)`` so the bot
    stops before your tolerance is breached. The cut level is lowered with it if needed (to 60%
    of the kill level), so halving sizes still happens first.

    Raises:
        ProfileError: if ``max_drawdown`` is not within (0, 1) or an override breaks a cap.
    """
    if not (max_drawdown.is_finite() and 0 < max_drawdown < 1):
        raise ProfileError("max_drawdown must be within (0, 1)")
    base = PRESETS[level]
    kill = min(base.kill_drawdown, max_drawdown * KILL_SAFETY_MARGIN, HARD_CAPS.kill_drawdown)
    cut = base.cut_drawdown if base.cut_drawdown < kill else kill * Decimal("0.6")
    try:
        return replace(base, kill_drawdown=kill, cut_drawdown=cut, **overrides)  # type: ignore[arg-type]
    except TypeError as exc:
        raise ProfileError(str(exc)) from exc
