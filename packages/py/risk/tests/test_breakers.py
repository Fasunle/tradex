from dataclasses import replace
from decimal import Decimal

import pytest

from tradex_risk.breakers import CUT_MULTIPLIER, BreakerKind, Breakers
from tradex_risk.limits import PRESETS, RiskLevel
from tradex_risk.testing import portfolio

D = Decimal
P = PRESETS[RiskLevel.MODERATE]  # daily 2.5%, weekly 5%, cut 10%, kill 15%
REASON = "reviewed the losses, market normal"


def test_all_clear() -> None:
    s = Breakers().evaluate(portfolio(), P)
    assert s.allow_entries
    assert s.size_multiplier == 1
    assert s.tripped == ()
    assert s.detail == "ok"


def test_daily_loss_blocks_entries_only_for_the_day() -> None:
    b = Breakers()
    s = b.evaluate(portfolio("97500", day="100000"), P)
    assert not s.allow_entries
    assert s.tripped == (BreakerKind.DAILY,)
    assert b.evaluate(portfolio("97500", day="97500", peak="97500"), P).allow_entries


def test_daily_loss_just_below_limit_passes() -> None:
    assert Breakers().evaluate(portfolio("97501", day="100000", peak="97501"), P).allow_entries


def test_weekly_loss_latches_until_manual_reset() -> None:
    b = Breakers()
    s = b.evaluate(portfolio("95000", week="100000", day="95000", peak="95000"), P)
    assert BreakerKind.WEEKLY in s.tripped
    assert not s.allow_entries
    # recovering doesn't clear it
    s = b.evaluate(portfolio("99000", week="100000", day="99000", peak="99000"), P)
    assert not s.allow_entries
    reset = b.reset_weekly(REASON)
    assert reset.kind is BreakerKind.WEEKLY
    assert reset.reason == REASON
    # the rest of the week is measured from equity at reset
    assert b.evaluate(portfolio("99000", week="100000", day="99000", peak="99000"), P).allow_entries
    s = b.evaluate(portfolio("94000", week="100000", day="94000", peak="94000"), P)
    assert not s.allow_entries  # another 5% from the reset level latches again


def test_weekly_override_dropped_on_new_week() -> None:
    b = Breakers()
    b.evaluate(portfolio("95000", week="100000", day="95000", peak="95000"), P)
    b.reset_weekly(REASON)
    b.evaluate(portfolio("95000", week="100000", day="95000", peak="95000"), P)
    s = b.evaluate(portfolio("95000", week="95000", day="95000", peak="95000"), P)
    assert s.allow_entries


def test_drawdown_cut_halves_sizes() -> None:
    s = Breakers().evaluate(portfolio("90000", peak="100000", day="90000", week="90000"), P)
    assert s.allow_entries
    assert s.size_multiplier == CUT_MULTIPLIER
    assert s.tripped == (BreakerKind.CUT,)


def test_kill_switch_latches_and_fires_once() -> None:
    b = Breakers()
    s = b.evaluate(portfolio("85000", peak="100000", day="85000", week="85000"), P)
    assert s.kill_triggered
    assert not s.allow_entries
    assert b.killed
    s = b.evaluate(portfolio("99000", peak="100000", day="99000", week="99000"), P)
    assert not s.kill_triggered  # already latched
    assert BreakerKind.KILL in s.tripped
    assert not s.allow_entries


def test_restart_needs_a_written_reason_and_rebases_drawdown() -> None:
    b = Breakers()
    b.evaluate(portfolio("85000", peak="100000", day="85000", week="85000"), P)
    with pytest.raises(ValueError, match="reason"):
        b.restart("  ok  ")
    reset = b.restart(REASON)
    assert reset.kind is BreakerKind.KILL
    assert not b.killed
    s = b.evaluate(portfolio("85000", peak="100000", day="85000", week="85000"), P)
    assert s.allow_entries  # drawdown now measured from 85k
    assert b.drawdown(portfolio("80000", peak="100000")) == D(5000) / D(85000)


def test_peak_tracks_new_highs() -> None:
    b = Breakers()
    b.evaluate(portfolio("100000"), P)
    b.evaluate(portfolio("120000", peak="100000"), P)
    assert b.drawdown(portfolio("108000", peak="100000")) == D("0.1")


def test_manual_kill() -> None:
    b = Breakers()
    with pytest.raises(ValueError, match="reason"):
        b.kill("")
    b.kill("flatten all from Telegram")
    assert not b.evaluate(portfolio(), P).allow_entries


def test_error_halt_and_success_reset() -> None:
    p = replace(P, max_errors=3)
    b = Breakers()
    assert not b.record_error(p)
    assert not b.record_error(p)
    b.record_success()  # consecutive count resets
    assert not b.record_error(p)
    assert not b.record_error(p)
    assert b.record_error(p)
    assert b.halted
    b.record_success()  # an active halt stays latched
    assert b.halted
    s = b.evaluate(portfolio(), p)
    assert BreakerKind.ERRORS in s.tripped
    assert not s.allow_entries
    b.restart(REASON)
    assert b.evaluate(portfolio(), p).allow_entries
    assert b.record_error(p) is False  # the count restarted from zero


def test_weekly_reset_at_zero_equity_falls_back_to_week_start() -> None:
    b = Breakers()
    b.reset_weekly(REASON)
    s = b.evaluate(portfolio("0", cash="0", week="100000", day="100000", peak="100000"), P)
    assert BreakerKind.WEEKLY in s.tripped


def test_reconciliation_mismatch_blocks_entries_until_reset_with_a_reason() -> None:
    b = Breakers()
    b.halt_reconciliation("BTC/USD: ours 0.5, broker 0.4")
    s = b.evaluate(portfolio(), P)
    assert not s.allow_entries
    assert s.tripped == (BreakerKind.RECONCILIATION,)
    assert "BTC/USD: ours 0.5, broker 0.4" in s.detail
    b.halt_reconciliation("second mismatch keeps the first detail too")
    assert "second mismatch" in b.evaluate(portfolio(), P).detail
    with pytest.raises(ValueError, match="reason"):
        b.reset_reconciliation("ok")
    reset = b.reset_reconciliation(REASON)
    assert reset.kind is BreakerKind.RECONCILIATION
    assert b.evaluate(portfolio(), P).allow_entries
    assert not b.reconciliation_halted


def test_restart_does_not_clear_a_reconciliation_halt() -> None:
    b = Breakers()
    b.halt_reconciliation("cash differs by 250.00")
    b.restart(REASON)
    assert b.reconciliation_halted
    assert not b.evaluate(portfolio(), P).allow_entries
