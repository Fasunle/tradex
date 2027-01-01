"""What the trading cycle writes down about each decision (spec 019).

A record is made after the order step and is never read back by the cycle, so it can't change a
trade. ``reservation_id`` (buys) and ``client_order_id`` link it to its proposal, order and fills.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Protocol

from tradex_core.market import InstrumentRef
from tradex_risk.model import Intent


class Outcome(StrEnum):
    SENT = "sent"  # the order went to the OMS (the broker may still refuse it)
    WAITING = "waiting"  # queued for your approval
    REFUSED = "refused"  # by a risk check, or no order could be built
    SKIPPED = "skipped"  # vetoed by research, or without a stop
    SIGNAL_ONLY = "signal_only"  # a bot that doesn't trade (L0)


@dataclass(frozen=True, slots=True)
class DecisionRecord:
    at: datetime
    bot_id: str
    strategy: str
    params: Mapping[str, Any]
    ref: InstrumentRef
    intent: Intent
    price: Decimal
    stop: Decimal | None
    strength: float | None  # None when research, not the strategy, wants to sell
    reason: str
    regime: str
    facts: Mapping[str, float | None]  # tradex_quant.facts
    outcome: Outcome
    detail: str
    reservation_id: str | None = None
    client_order_id: str | None = None


class DecisionLog(Protocol):
    def record(self, decision: DecisionRecord) -> None: ...


class NoDecisionLog:
    """Keeps nothing (tests, and callers without a journal)."""

    def record(self, decision: DecisionRecord) -> None:
        """Ignore the decision."""


__all__ = ["DecisionLog", "DecisionRecord", "NoDecisionLog", "Outcome"]
