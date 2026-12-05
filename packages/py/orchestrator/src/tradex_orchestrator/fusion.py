"""Signals + research → risk proposals (spec 009, doc 02 §3.4, doc 04 §3.5).

The LLM's say is bounded: the latest stored research report becomes a verdict that can only
confirm, downsize or veto (factor 1 / 0.5 / 0). No report, a stale one, or a weak one means
quant-only at half size. Sizing itself stays in the risk engine.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from tradex_core.market import InstrumentRef
from tradex_quant.regime import RegimeState
from tradex_quant.strategy import Direction, Signal
from tradex_risk.model import Intent, LlmVerdict, Proposal

MAX_REPORT_AGE = timedelta(days=7)
MIN_CONFIRM_CONVICTION = 3


class ReportVerdict(enum.StrEnum):
    BULLISH = "bullish"
    NEUTRAL = "neutral"
    BEARISH = "bearish"
    AVOID = "avoid"


@dataclass(frozen=True, slots=True)
class ReportView:
    """What the orchestrator needs from a research report (the engine maps stored reports)."""

    symbol: str
    verdict: ReportVerdict
    conviction: int
    red_flags: int
    as_of: datetime
    horizon_days: int


@dataclass(frozen=True, slots=True)
class Verdict:
    verdict: LlmVerdict
    reason: str


def verdict_for(report: ReportView | None, now: datetime) -> Verdict:
    """The bounded verdict for one symbol (table in spec 009)."""
    if report is None:
        return Verdict(LlmVerdict.DOWNSIZE, "no research: quant-only at reduced size")
    age = now - report.as_of
    if age > min(MAX_REPORT_AGE, timedelta(days=report.horizon_days)) or age < timedelta(0):
        return Verdict(LlmVerdict.DOWNSIZE, f"research from {report.as_of:%Y-%m-%d} is stale")
    if report.verdict in {ReportVerdict.BEARISH, ReportVerdict.AVOID}:
        return Verdict(LlmVerdict.VETO, f"research verdict {report.verdict}")
    weak = report.conviction < MIN_CONFIRM_CONVICTION or report.red_flags > 0
    if report.verdict is ReportVerdict.BULLISH and not weak:
        return Verdict(LlmVerdict.CONFIRM, f"bullish, conviction {report.conviction}")
    return Verdict(
        LlmVerdict.DOWNSIZE,
        f"{report.verdict}, conviction {report.conviction}, {report.red_flags} red flag(s)",
    )


class Skip(enum.StrEnum):
    VETOED = "vetoed"
    NO_STOP = "no_stop"
    NOT_HELD = "not_held"


@dataclass(frozen=True, slots=True)
class Fused:
    """A proposal for the risk gate, or why there is none."""

    signal: Signal
    proposal: Proposal | None
    verdict: Verdict | None
    skipped: Skip | None = None


def regime_multiplier(regime: RegimeState) -> Decimal:
    """The regime model's exposure multiplier (0.5 in risk-off by default), clamped to 0..1.
    The backtest sizer uses the same number, so paper sizes like the backtest."""
    value = Decimal(str(regime.exposure_multiplier))
    return min(max(value, Decimal(0)), Decimal(1))


def fuse(
    signal: Signal,
    report: ReportView | None,
    *,
    bot_id: str,
    entry_price: Decimal,
    held: Decimal,
    regime: RegimeState,
    now: datetime,
) -> Fused:
    """One signal → one proposal (or a skip). Exits are never vetoed or downsized."""
    if signal.direction is Direction.FLAT:
        if held <= 0:
            return Fused(signal, None, None, Skip.NOT_HELD)
        exit_ = Proposal(bot_id, signal.ref, Intent.EXIT, entry_price)
        return Fused(signal, exit_, None)
    verdict = verdict_for(report, now)
    if verdict.verdict is LlmVerdict.VETO:
        return Fused(signal, None, verdict, Skip.VETOED)
    if signal.stop_hint is None:
        return Fused(signal, None, verdict, Skip.NO_STOP)
    proposal = Proposal(
        bot_id,
        signal.ref,
        Intent.ENTRY,
        entry_price,
        stop=signal.stop_hint,
        strength=Decimal(str(signal.strength)),
        llm_verdict=verdict.verdict,
        regime_multiplier=regime_multiplier(regime),
    )
    return Fused(signal, proposal, verdict)


def research_exit(
    report: ReportView | None,
    *,
    bot_id: str,
    ref: InstrumentRef,
    entry_price: Decimal,
    now: datetime,
) -> Proposal | None:
    """A held symbol whose fresh research turned bearish/avoid is exited (spec 009)."""
    if report is None or verdict_for(report, now).verdict is not LlmVerdict.VETO:
        return None
    return Proposal(bot_id, ref, Intent.EXIT, entry_price)
