import json
import threading
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from tradex_core.clock import FixedClock
from tradex_research.budget import (
    BudgetExceededError,
    InMemorySpendLedger,
    JsonlSpendLedger,
    SpendBudget,
    SpendRecord,
)
from tradex_research.pricing import TokenUsage

DEC5 = datetime(2026, 12, 5, 12, tzinfo=UTC)  # December: 31 days


def _rec(at: datetime, cost: str) -> SpendRecord:
    return SpendRecord(at, "claude-opus-5-5", "deep_dive", "AAPL", TokenUsage(1, 2), Decimal(cost))


def test_daily_cap_is_the_monthly_cap_spread_over_the_month() -> None:
    budget = SpendBudget(InMemorySpendLedger(), FixedClock(DEC5), monthly_cap=Decimal(150))
    status = budget.status()
    assert status.daily_cap == Decimal("4.83")  # 150 / 31, rounded down
    assert status.remaining == Decimal("4.83")


def test_reserve_fails_closed_when_the_request_does_not_fit_today() -> None:
    ledger = InMemorySpendLedger([_rec(DEC5 - timedelta(hours=1), "4.00")])
    budget = SpendBudget(ledger, FixedClock(DEC5), monthly_cap=Decimal(150))
    budget.reserve(Decimal("0.80"))
    with pytest.raises(BudgetExceededError, match="only"):
        budget.reserve(Decimal("0.10"))  # 0.03 left after the open reservation
    budget.settle(Decimal("0.80"), _rec(DEC5, "0.50"))
    assert budget.status().spent_today == Decimal("4.50")
    budget.reserve(Decimal("0.33"))


def test_yesterday_does_not_count_today_but_the_month_does() -> None:
    ledger = InMemorySpendLedger([_rec(DEC5 - timedelta(days=1), "149.00")])
    budget = SpendBudget(ledger, FixedClock(DEC5), monthly_cap=Decimal(150))
    status = budget.status()
    assert status.spent_today == 0
    assert status.remaining == Decimal("1.00")  # month cap binds
    with pytest.raises(BudgetExceededError):
        budget.reserve(Decimal("1.01"))


def test_settle_without_a_record_just_releases() -> None:
    budget = SpendBudget(InMemorySpendLedger(), FixedClock(DEC5), monthly_cap=Decimal(31))
    budget.reserve(Decimal(1))
    budget.settle(Decimal(1), None)
    budget.reserve(Decimal(1))


def test_zero_cap_blocks_everything_and_negative_cap_is_invalid() -> None:
    budget = SpendBudget(InMemorySpendLedger(), FixedClock(DEC5), monthly_cap=Decimal(0))
    with pytest.raises(BudgetExceededError):
        budget.reserve(Decimal("0.000001"))
    with pytest.raises(ValueError, match=">= 0"):
        SpendBudget(InMemorySpendLedger(), FixedClock(DEC5), monthly_cap=Decimal(-1))


def test_concurrent_reservations_never_overspend() -> None:
    budget = SpendBudget(InMemorySpendLedger(), FixedClock(DEC5), monthly_cap=Decimal(31))
    granted: list[int] = []
    lock = threading.Lock()

    def worker() -> None:
        try:
            budget.reserve(Decimal("0.30"))
        except BudgetExceededError:
            return
        with lock:
            granted.append(1)

    threads = [threading.Thread(target=worker) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(granted) == 3  # daily cap $1.00


def test_jsonl_ledger_persists_and_sums_a_window(tmp_path: Path) -> None:
    path = tmp_path / "var" / "spend.jsonl"
    ledger = JsonlSpendLedger(path)
    assert ledger.spent_between(DEC5, DEC5 + timedelta(days=1)) == 0
    ledger.record(_rec(DEC5, "0.25"))
    ledger.record(_rec(DEC5 + timedelta(days=2), "1.00"))
    with path.open("a", encoding="utf-8") as fh:
        fh.write("\n")
    reopened = JsonlSpendLedger(path)
    assert reopened.spent_between(DEC5, DEC5 + timedelta(days=1)) == Decimal("0.25")
    first = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    assert first["usage"]["input"] == 1
    assert first["cost_usd"] == "0.25"
