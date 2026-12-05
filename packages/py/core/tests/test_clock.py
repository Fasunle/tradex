from datetime import UTC, datetime, timedelta, timezone

import pytest

from tradex_core.clock import FixedClock, SystemClock


def test_system_clock_is_utc_aware() -> None:
    assert SystemClock().now().tzinfo is UTC


def test_fixed_clock_advances_and_normalizes_to_utc() -> None:
    lagos = timezone(timedelta(hours=1))
    c = FixedClock(datetime(2026, 12, 5, 9, 0, tzinfo=lagos))
    assert c.now() == datetime(2026, 12, 5, 8, 0, tzinfo=UTC)
    c.advance(timedelta(minutes=5))
    assert c.now() == datetime(2026, 12, 5, 8, 5, tzinfo=UTC)
    c.set(datetime(2026, 12, 6, tzinfo=UTC))
    assert c.now().day == 6


def test_fixed_clock_rejects_naive_times() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        FixedClock(datetime(2026, 1, 1))  # noqa: DTZ001
    c = FixedClock(datetime(2026, 1, 1, tzinfo=UTC))
    with pytest.raises(ValueError, match="timezone-aware"):
        c.set(datetime(2026, 1, 2))  # noqa: DTZ001


def test_fixed_clock_never_goes_backwards() -> None:
    c = FixedClock(datetime(2026, 1, 2, tzinfo=UTC))
    with pytest.raises(ValueError, match="backwards"):
        c.advance(timedelta(seconds=-1))
    with pytest.raises(ValueError, match="backwards"):
        c.set(datetime(2026, 1, 1, tzinfo=UTC))
