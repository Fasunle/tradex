"""How much a bot has lost today and since its peak, and whether that stops it (spec 015).

Pure: ``assess`` maps (limits, allocation, previous state, P&L now) to the next state. Paper, live
and backtests share it. The caller stores the state, so a restart never forgets a loss.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from tradex_risk.limits import LossLimits

_ZERO = Decimal(0)


@dataclass(frozen=True, slots=True)
class LossState:
    """A bot's P&L marks. P&L is everything it made since it started: closed trades, fees and
    open positions at the current price."""

    day: date  # UTC
    day_start_pnl: Decimal
    peak_pnl: Decimal
    last_pnl: Decimal
    day_stopped: bool = False  # hit the daily limit; clears the next day
    halted: bool = False  # hit the maximum loss; clears only when you resume the bot

    @property
    def lost_today(self) -> Decimal:
        return max(_ZERO, self.day_start_pnl - self.last_pnl)

    @property
    def lost_from_peak(self) -> Decimal:
        return max(_ZERO, self.peak_pnl - self.last_pnl)

    @property
    def blocked(self) -> str | None:
        """Why the bot may not hold or open positions; None if it may."""
        if self.halted:
            return "maximum loss reached: resume the bot with a reason"
        if self.day_stopped:
            return "daily loss limit reached: it trades again tomorrow (UTC)"
        return None


def assess(
    limits: LossLimits, allocation: Decimal, state: LossState | None, pnl: Decimal, day: date
) -> LossState:
    """The bot's state after seeing ``pnl`` on ``day``. Tripped limits stay tripped."""
    if state is None:
        state = LossState(day, pnl, pnl, pnl)
    elif day > state.day:
        # From the last P&L we saw, so a gap while the market or the engine was off counts too.
        state = replace(state, day=day, day_start_pnl=state.last_pnl, day_stopped=False)
    state = replace(state, last_pnl=pnl, peak_pnl=max(state.peak_pnl, pnl))
    return replace(
        state,
        day_stopped=state.day_stopped or _reached(state.lost_today, allocation * limits.daily_loss),
        halted=state.halted or _reached(state.lost_from_peak, allocation * limits.max_loss),
    )


def _reached(loss: Decimal, limit: Decimal) -> bool:
    return loss > 0 and loss >= limit


def resume(state: LossState) -> LossState:
    """After you resume a halted bot: the maximum loss counts from here. Today's limit stays."""
    return replace(state, halted=False, peak_pnl=state.last_pnl)


__all__ = ["LossState", "assess", "resume"]
