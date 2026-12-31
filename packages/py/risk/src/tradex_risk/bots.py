"""Bots: one strategy x one market x its own capital allocation (doc 02 §3.9)."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from decimal import Decimal

from tradex_core.market import AssetClass
from tradex_risk.limits import LossLimits


class BotConfigError(ValueError):
    """A bot's configuration or the set of allocations is invalid."""


@dataclass(frozen=True, slots=True)
class Bot:
    id: str
    strategy_id: str
    asset_classes: frozenset[AssetClass]
    allocation: Decimal  # the bot's own capital cap
    max_positions: int
    risk_per_trade: Decimal | None = None  # tighter than the profile's, if set
    paused: bool = False
    limits: LossLimits | None = None  # its own loss limits (spec 015); the engine always sets them

    def __post_init__(self) -> None:
        if not self.id or not self.strategy_id:
            raise BotConfigError("bot id and strategy_id are required")
        if not self.asset_classes:
            raise BotConfigError("a bot trades at least one asset class")
        if not (self.allocation.is_finite() and self.allocation >= 0):
            raise BotConfigError("allocation must be a non-negative amount")
        if self.max_positions < 1:
            raise BotConfigError("max_positions must be >= 1")
        rpt = self.risk_per_trade
        if rpt is not None and not (rpt.is_finite() and rpt > 0):
            raise BotConfigError("risk_per_trade must be positive")


class BotBook:
    """The configured bots. The sum of allocations never exceeds trading capital."""

    def __init__(self, trading_capital: Decimal, bots: Iterable[Bot] = ()) -> None:
        self._capital = trading_capital
        self._bots: dict[str, Bot] = {}
        for bot in bots:
            self.upsert(bot)

    def __iter__(self) -> Iterator[Bot]:
        return iter(self._bots.values())

    def __len__(self) -> int:
        return len(self._bots)

    def get(self, bot_id: str) -> Bot | None:
        return self._bots.get(bot_id)

    @property
    def trading_capital(self) -> Decimal:
        return self._capital

    @property
    def allocated(self) -> Decimal:
        return sum((b.allocation for b in self._bots.values()), Decimal(0))

    def upsert(self, bot: Bot) -> None:
        """Add or replace a bot. Raises if allocations would exceed trading capital."""
        others = sum((b.allocation for b in self._bots.values() if b.id != bot.id), Decimal(0))
        if others + bot.allocation > self._capital:
            raise BotConfigError(
                f"allocations {others + bot.allocation} would exceed trading capital "
                f"{self._capital}"
            )
        self._bots[bot.id] = bot

    def set_paused(self, bot_id: str, paused: bool) -> None:
        bot = self._bots.get(bot_id)
        if bot is None:
            raise BotConfigError(f"unknown bot {bot_id!r}")
        self._bots[bot_id] = replace(bot, paused=paused)

    def remove(self, bot_id: str) -> None:
        """Take a deleted bot out (spec 013). Only ever lowers the allocated total."""
        if self._bots.pop(bot_id, None) is None:
            raise BotConfigError(f"unknown bot {bot_id!r}")

    def set_trading_capital(self, capital: Decimal) -> None:
        """Change the cap. Lowering is always allowed (doc 09 §2), even below the allocations:
        the gate then rejects entries until the bots are shrunk (fail closed)."""
        if not (capital.is_finite() and capital >= 0):
            raise BotConfigError("trading capital must be a non-negative amount")
        self._capital = capital

    def consistent_with(self, trading_capital: Decimal) -> bool:
        """True if the allocations fit in ``trading_capital`` (the gate fails closed if not)."""
        return self.allocated <= trading_capital
