"""The Claude spend cap (doc 07 D7): $150/month, enforced per day.

Every request first reserves its worst-case cost against today's remaining budget; if it doesn't
fit, the request is not sent (fail closed). After the response, the actual cost is recorded in an
append-only spend ledger. The daily cap is the monthly cap spread over the days of the month, and
the month total is checked too, so a busy day can't push the month over.
"""

from __future__ import annotations

import calendar
import json
import logging
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import ROUND_FLOOR, Decimal
from pathlib import Path
from typing import Protocol

from tradex_core.clock import Clock
from tradex_research.pricing import TokenUsage

log = logging.getLogger(__name__)
_CENT = Decimal("0.01")


@dataclass(frozen=True, slots=True)
class SpendRecord:
    at: datetime
    model: str
    purpose: str
    subject: str
    usage: TokenUsage
    cost_usd: Decimal


class SpendLedger(Protocol):
    def record(self, entry: SpendRecord) -> None: ...

    def spent_between(self, start: datetime, end: datetime) -> Decimal: ...


@dataclass
class InMemorySpendLedger:
    entries: list[SpendRecord] = field(default_factory=list)

    def record(self, entry: SpendRecord) -> None:
        self.entries.append(entry)

    def spent_between(self, start: datetime, end: datetime) -> Decimal:
        return sum((e.cost_usd for e in self.entries if start <= e.at < end), Decimal(0))


class JsonlSpendLedger:
    """Append-only JSON lines file, one line per API request. Survives restarts."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def record(self, entry: SpendRecord) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        line = {
            "at": entry.at.isoformat(),
            "model": entry.model,
            "purpose": entry.purpose,
            "subject": entry.subject,
            "cost_usd": str(entry.cost_usd),
            "usage": {
                "input": entry.usage.input_tokens,
                "output": entry.usage.output_tokens,
                "cache_read": entry.usage.cache_read_tokens,
                "cache_write_5m": entry.usage.cache_write_5m_tokens,
                "cache_write_1h": entry.usage.cache_write_1h_tokens,
                "web_searches": entry.usage.web_searches,
                "web_fetches": entry.usage.web_fetches,
            },
        }
        with self._path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(line) + "\n")

    def spent_between(self, start: datetime, end: datetime) -> Decimal:
        if not self._path.exists():
            return Decimal(0)
        total = Decimal(0)
        with self._path.open(encoding="utf-8") as fh:
            for raw in fh:
                if not raw.strip():
                    continue
                row = json.loads(raw)
                if start <= datetime.fromisoformat(row["at"]) < end:
                    total += Decimal(row["cost_usd"])
        return total


class BudgetExceededError(RuntimeError):
    """The next request could cost more than what's left today (or this month)."""


@dataclass(frozen=True, slots=True)
class BudgetStatus:
    daily_cap: Decimal
    spent_today: Decimal
    monthly_cap: Decimal
    spent_month: Decimal

    @property
    def remaining(self) -> Decimal:
        return max(
            Decimal(0),
            min(self.daily_cap - self.spent_today, self.monthly_cap - self.spent_month),
        )


def _day_start(now: datetime) -> datetime:
    return datetime(now.year, now.month, now.day, tzinfo=UTC)


def _month_bounds(now: datetime) -> tuple[datetime, datetime, int]:
    days = calendar.monthrange(now.year, now.month)[1]
    start = datetime(now.year, now.month, 1, tzinfo=UTC)
    return start, start + timedelta(days=days), days


class SpendBudget:
    """Shared by every caller in the process; reservations are serialized by a lock."""

    def __init__(self, ledger: SpendLedger, clock: Clock, *, monthly_cap: Decimal) -> None:
        if monthly_cap < 0:
            raise ValueError("monthly cap must be >= 0")
        self._ledger = ledger
        self._clock = clock
        self._monthly_cap = monthly_cap
        self._lock = threading.Lock()
        self._reserved = Decimal(0)

    def status(self) -> BudgetStatus:
        now = self._clock.now().astimezone(UTC)
        month_start, month_end, days = _month_bounds(now)
        day = _day_start(now)
        return BudgetStatus(
            daily_cap=(self._monthly_cap / days).quantize(_CENT, rounding=ROUND_FLOOR),
            spent_today=self._ledger.spent_between(day, day + timedelta(days=1)),
            monthly_cap=self._monthly_cap,
            spent_month=self._ledger.spent_between(month_start, month_end),
        )

    def reserve(self, amount: Decimal) -> None:
        """Hold ``amount`` for one request, or raise :class:`BudgetExceededError`."""
        with self._lock:
            remaining = self.status().remaining - self._reserved
            if amount > remaining:
                raise BudgetExceededError(
                    f"request could cost ${amount}, only ${max(remaining, Decimal(0))} left"
                )
            self._reserved += amount

    def settle(self, reserved: Decimal, entry: SpendRecord | None) -> None:
        """Release a reservation and record what the request actually cost (if it ran)."""
        with self._lock:
            self._reserved -= reserved
            if entry is not None:
                self._ledger.record(entry)
                log.info(
                    "claude spend",
                    extra={
                        "model": entry.model,
                        "purpose": entry.purpose,
                        "subject": entry.subject,
                        "cost_usd": str(entry.cost_usd),
                        "input_tokens": entry.usage.input_tokens,
                        "cache_read_tokens": entry.usage.cache_read_tokens,
                        "output_tokens": entry.usage.output_tokens,
                    },
                )
