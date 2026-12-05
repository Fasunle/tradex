"""Circuit breakers (doc 04 §2, §6).

| Breaker | Trigger | Effect | Clears |
|---|---|---|---|
| daily loss | equity down ``daily_loss`` since the day started | no new entries | next day |
| weekly loss | down ``weekly_loss`` since the week started | no new entries | manual reset |
| drawdown cut | down ``cut_drawdown`` from peak | sizes x 0.5 | recovery |
| kill switch | down ``kill_drawdown`` from peak, or manual | flatten + halt | manual restart |
| error halt | ``max_errors`` errors in a row | halt | manual restart |

Exits are never blocked by any breaker. Latched breakers need a written reason to clear; the
caller stores it in the audit log.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from decimal import Decimal

from tradex_risk.limits import RiskProfile
from tradex_risk.model import Portfolio

CUT_MULTIPLIER = Decimal("0.5")
_MIN_REASON = 10  # characters: "ok" is not a reason


class BreakerKind(enum.StrEnum):
    DAILY = "daily_loss"
    WEEKLY = "weekly_loss"
    CUT = "drawdown_cut"
    KILL = "kill_switch"
    ERRORS = "error_halt"
    RECONCILIATION = "reconciliation"


@dataclass(frozen=True, slots=True)
class BreakerStatus:
    allow_entries: bool
    size_multiplier: Decimal
    tripped: tuple[BreakerKind, ...]
    detail: str
    kill_triggered: bool = False  # True only on the evaluation that fired the kill switch


@dataclass(frozen=True, slots=True)
class BreakerReset:
    """A manual reset, for the audit log."""

    kind: BreakerKind
    reason: str


def _loss(base: Decimal, equity: Decimal) -> Decimal:
    return (base - equity) / base


class Breakers:
    """Breaker state for one account. Not thread-safe on its own: the risk gate serializes it."""

    def __init__(self) -> None:
        self._killed: str | None = None
        self._halted = False
        self._weekly_latched = False
        self._errors = 0
        self._peak: Decimal | None = None  # drawdown peak; rebased to equity after a restart
        self._rebase_peak = False
        self._week_override: tuple[Decimal, Decimal] | None = None  # (week start seen, base)
        self._rebase_week = False
        self._reconcile: list[str] = []  # books != broker: entries stop until a manual reset

    @property
    def killed(self) -> bool:
        return self._killed is not None

    @property
    def halted(self) -> bool:
        return self._halted

    @property
    def reconciliation_halted(self) -> bool:
        return bool(self._reconcile)

    def drawdown(self, portfolio: Portfolio) -> Decimal:
        peak = self._update_peak(portfolio)
        return max(Decimal(0), _loss(peak, portfolio.equity))

    def _update_peak(self, portfolio: Portfolio) -> Decimal:
        if self._peak is None:
            self._peak = portfolio.peak_equity
        if self._rebase_peak:
            self._peak = portfolio.equity
            self._rebase_peak = False
        self._peak = max(self._peak, portfolio.equity)
        return self._peak

    def _week_base(self, portfolio: Portfolio) -> Decimal:
        start = portfolio.week_start_equity
        if self._rebase_week:
            # Rebase to equity at reset; an empty account has no base, so keep the week start.
            self._week_override = (start, portfolio.equity) if portfolio.equity > 0 else None
            self._rebase_week = False
        if self._week_override is not None and self._week_override[0] != start:
            self._week_override = None  # a new week started
        return self._week_override[1] if self._week_override else start

    def evaluate(self, portfolio: Portfolio, profile: RiskProfile) -> BreakerStatus:
        """Check every breaker against the current account state (call before each entry)."""
        tripped: list[BreakerKind] = []
        notes: list[str] = []
        fired = False
        drawdown = self.drawdown(portfolio)
        if drawdown >= profile.kill_drawdown and self._killed is None:
            self._killed = f"drawdown {drawdown:.2%} >= {profile.kill_drawdown:.2%}"
            fired = True
        if self._killed is not None:
            tripped.append(BreakerKind.KILL)
            notes.append(f"kill switch: {self._killed}")
        if self._halted:
            tripped.append(BreakerKind.ERRORS)
            notes.append(f"halted after {self._errors} errors")
        if self._reconcile:
            tripped.append(BreakerKind.RECONCILIATION)
            notes.append("reconciliation mismatch: " + " | ".join(self._reconcile))
        if _loss(self._week_base(portfolio), portfolio.equity) >= profile.weekly_loss:
            self._weekly_latched = True
        if self._weekly_latched:
            tripped.append(BreakerKind.WEEKLY)
            notes.append("weekly loss limit reached; reset needed")
        daily = _loss(portfolio.day_start_equity, portfolio.equity)
        if daily >= profile.daily_loss:
            tripped.append(BreakerKind.DAILY)
            notes.append(f"daily loss {daily:.2%} >= {profile.daily_loss:.2%}")
        multiplier = Decimal(1)
        if drawdown >= profile.cut_drawdown:
            tripped.append(BreakerKind.CUT)
            notes.append(f"drawdown {drawdown:.2%}: sizes halved")
            multiplier = CUT_MULTIPLIER
        blocking = {
            BreakerKind.KILL,
            BreakerKind.ERRORS,
            BreakerKind.RECONCILIATION,
            BreakerKind.WEEKLY,
            BreakerKind.DAILY,
        }
        allow = not blocking.intersection(tripped)
        return BreakerStatus(allow, multiplier, tuple(tripped), "; ".join(notes) or "ok", fired)

    # -- events ----------------------------------------------------------------------------
    def record_error(self, profile: RiskProfile) -> bool:
        """Count an error (e.g. broker reject, reconciliation mismatch). True if now halted."""
        self._errors += 1
        if self._errors >= profile.max_errors:
            self._halted = True
        return self._halted

    def record_success(self) -> None:
        """A clean cycle resets the consecutive-error count (an active halt stays latched)."""
        if not self._halted:
            self._errors = 0

    def kill(self, reason: str) -> None:
        """Manual kill switch (dashboard / Telegram)."""
        self._killed = _check_reason(reason)

    def halt_reconciliation(self, detail: str) -> None:
        """Our books disagree with the broker (positions or cash): stop entries (spec 008)."""
        self._reconcile.append(detail)

    # -- manual resets (need a written reason, stored in the audit log by the caller) --------
    def restart(self, reason: str) -> BreakerReset:
        """Clear the kill switch and error halt. Drawdown is measured from equity at restart."""
        text = _check_reason(reason)
        self._killed = None
        self._halted = False
        self._errors = 0
        self._rebase_peak = True
        return BreakerReset(BreakerKind.KILL, text)

    def reset_reconciliation(self, reason: str) -> BreakerReset:
        """Clear a reconciliation halt after the books were checked. ``restart`` doesn't."""
        text = _check_reason(reason)
        self._reconcile.clear()
        return BreakerReset(BreakerKind.RECONCILIATION, text)

    def reset_weekly(self, reason: str) -> BreakerReset:
        """Clear the weekly latch; the rest of the week is measured from equity at reset."""
        text = _check_reason(reason)
        self._weekly_latched = False
        self._rebase_week = True
        return BreakerReset(BreakerKind.WEEKLY, text)


def _check_reason(reason: str) -> str:
    text = reason.strip()
    if len(text) < _MIN_REASON:
        raise ValueError(f"a written reason of at least {_MIN_REASON} characters is required")
    return text
