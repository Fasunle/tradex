"""A bot's own loss limits (spec 015): ceilings, the stop and size they give, the P&L state."""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tradex_core.settings import TradingMode
from tradex_risk.engine import RiskEngine
from tradex_risk.gate import RiskGate
from tradex_risk.limits import (
    HARD_CAPS,
    LOSS_CEILINGS,
    PRESETS,
    LossLimitError,
    LossLimits,
    RiskLevel,
)
from tradex_risk.loss_state import LossState, assess, resume
from tradex_risk.testing import book, bot, entry, exit_, holding, market, portfolio

D = Decimal
DAY = date(2026, 12, 7)
LIMITS = LossLimits()
CAPITAL = D(10_000)


def test_defaults_and_ceilings_are_the_ones_you_approved() -> None:
    assert LossLimits(D("0.01"), D("0.005"), D("0.02"), D("0.10")) == LIMITS
    assert dict(LOSS_CEILINGS) == {
        "stop_loss": D("0.10"),
        "risk_per_trade": D("0.02"),
        "daily_loss": D("0.05"),
        "max_loss": D("0.30"),
    }
    assert HARD_CAPS.bot_max_loss == D("0.30")


@pytest.mark.parametrize("name", list(LOSS_CEILINGS))
def test_each_limit_must_be_positive_and_within_its_ceiling(name: str) -> None:
    cap = LOSS_CEILINGS[name]
    assert getattr(LossLimits(**{name: cap}), name) == cap
    for bad in (D(0), D("-0.01"), cap + D("0.0001"), D("NaN"), D("Infinity")):
        with pytest.raises(LossLimitError, match=f"^{name} must be above 0 and at most {cap}"):
            LossLimits(**{name: bad})


def test_looser_means_any_limit_allows_a_bigger_loss() -> None:
    assert not LIMITS.looser_than(LIMITS)
    tighter = replace(LIMITS, stop_loss=D("0.005"))
    assert not tighter.looser_than(LIMITS)
    assert LIMITS.looser_than(tighter)
    assert replace(tighter, max_loss=D("0.11")).looser_than(LIMITS)


# ------------------------------------------------------------------ stop and size


def _decide(stop: str | None, limits: LossLimits = LIMITS, price: str = "100"):  # type: ignore[no-untyped-def]
    b = replace(bot(allocation="10000"), limits=limits)
    g = RiskGate(RiskEngine(PRESETS[RiskLevel.AGGRESSIVE]), book(b), mode=TradingMode.PAPER)
    g.set_loss_block("b1", None)
    return g.evaluate_and_reserve(
        entry(price=price, stop=stop), portfolio(), market(price=price, vol=0.01)
    )


@pytest.mark.parametrize(
    ("strategy_stop", "expected"),
    [("95", "99"), ("99.5", "99.5"), (None, "99")],  # the one closest to the entry wins
)
def test_the_tightest_stop_wins(strategy_stop: str | None, expected: str) -> None:
    d = _decide(strategy_stop)
    assert d.approved
    assert d.stop == D(expected)


def test_a_strategy_stop_above_the_entry_is_still_refused() -> None:
    assert not _decide("101").approved


def test_the_spec_example_buys_5000_and_risks_50() -> None:
    d = _decide(None)
    assert d.quantity * 100 == D(5000)
    assert d.binding_limit == "bot_risk"
    assert d.stop is not None
    assert d.quantity * (100 - d.stop) == D(50)


def test_a_wider_stop_means_a_smaller_position() -> None:
    d = _decide(None, replace(LIMITS, stop_loss=D("0.10")))
    assert d.quantity == D(5)  # 5 x $10 = $50


@given(
    stop_loss=st.decimals("0.001", "0.10", places=3),
    risk=st.decimals("0.001", "0.02", places=3),
    price=st.integers(1, 5000),
)
def test_planned_loss_never_exceeds_the_risk_per_trade(
    stop_loss: Decimal, risk: Decimal, price: int
) -> None:
    limits = LossLimits(stop_loss=stop_loss, risk_per_trade=risk)
    d = _decide(None, limits, str(price))
    if d.approved:
        assert d.stop is not None
        assert price * (1 - stop_loss) <= d.stop < price
        assert d.quantity * (price - d.stop) <= 10_000 * risk


# ------------------------------------------------------------------ gate


def _gate(limits: LossLimits | None = LIMITS) -> RiskGate:
    b = replace(bot(), limits=limits)
    return RiskGate(RiskEngine(PRESETS[RiskLevel.MODERATE]), book(b), mode=TradingMode.PAPER)


def test_a_blocked_bot_cannot_enter_but_can_exit() -> None:
    g = _gate()
    assert g.loss_block("b1") == "loss limits not checked yet"  # fail closed at start
    first = g.evaluate_and_reserve(entry(), portfolio(), market())
    assert not first.approved
    assert "loss limits not checked yet" in first.reason
    g.set_loss_block("b1", None)
    assert g.evaluate_and_reserve(entry(), portfolio(), market()).approved
    g.set_loss_block("b1", "stopped")
    assert g.loss_block("b1") == "stopped"
    pf = portfolio(holdings=(holding(qty="10"),))
    assert g.evaluate_and_reserve(exit_(), pf, market()).approved


@pytest.mark.parametrize("how", ["kill", "reconciliation", "errors"])
def test_a_halt_blocks_entries_that_were_approved_before_it(how: str) -> None:
    g = _gate()
    assert g.entry_block("b1") == "loss limits not checked yet"
    g.set_loss_block("b1", None)
    assert g.entry_block("b1") is None
    if how == "kill":
        g.kill("stopped by hand")
    elif how == "reconciliation":
        g.halt_reconciliation("positions differ")
    else:
        for _ in range(g.profile.max_errors):
            g.record_error()
    assert g.entry_block("b1") == "trading is halted: re-arm it first"
    assert g.loss_block("b1") is None


def test_bots_without_limits_and_removed_bots_are_not_blocked() -> None:
    g = _gate(None)
    g.set_loss_block("b1", "ignored")
    assert g.loss_block("b1") is None
    assert g.loss_block("nobody") is None
    g = _gate()
    g.set_loss_block("b1", None)
    g.remove_bot("b1")
    g.upsert_bot(replace(bot(), limits=LIMITS))
    assert g.loss_block("b1") == "loss limits not checked yet"  # a new bot starts unchecked


# ------------------------------------------------------------------ state


def _run(*pnls: str, day: date = DAY) -> LossState:
    state: LossState | None = None
    for pnl in pnls:
        state = assess(LIMITS, CAPITAL, state, D(pnl), day)
    assert state is not None
    return state


def test_the_first_check_starts_from_the_pnl_it_finds() -> None:
    assert _run("-3000") == LossState(DAY, D(-3000), D(-3000), D(-3000))


def test_the_daily_limit_trips_at_exactly_2_percent_and_stays() -> None:
    assert _run("0", "-199.99").blocked is None
    tripped = _run("0", "-200")
    assert tripped.day_stopped
    assert not tripped.halted
    assert tripped.lost_today == 200
    assert tripped.blocked == "daily loss limit reached: it trades again tomorrow (UTC)"
    assert _run("0", "-200", "500").day_stopped


def test_a_new_day_clears_the_daily_stop_and_counts_the_gap() -> None:
    state = _run("0", "-200")
    clear = assess(LIMITS, CAPITAL, state, D(-250), DAY + timedelta(days=1))
    assert not clear.day_stopped
    assert clear.lost_today == 50  # since the last P&L we saw, not since midnight's first price
    gap = assess(LIMITS, CAPITAL, state, D(-400), DAY + timedelta(days=1))
    assert gap.day_stopped
    earlier = assess(LIMITS, CAPITAL, state, D(-200), DAY - timedelta(days=1))
    assert earlier.day == DAY  # a clock going back never clears a stop
    assert earlier.day_stopped


def test_the_maximum_loss_counts_from_the_peak_and_needs_a_resume() -> None:
    state = _run("0", "500")
    for i, pnl in enumerate(("350", "200", "50", "-100", "-250", "-400", "-499.99"), 1):
        state = assess(LIMITS, CAPITAL, state, D(pnl), DAY + timedelta(days=i))
    assert state.blocked is None
    halted = assess(LIMITS, CAPITAL, state, D(-500), DAY + timedelta(days=8))
    assert halted.halted
    assert halted.lost_from_peak == 1000
    assert halted.blocked == "maximum loss reached: resume the bot with a reason"
    later = assess(LIMITS, CAPITAL, halted, D(5000), DAY + timedelta(days=9))
    assert later.halted
    back = resume(replace(halted, day_stopped=True))
    assert (back.halted, back.peak_pnl, back.lost_from_peak) == (False, D(-500), D(0))
    assert back.day_stopped  # today's limit isn't skipped by resuming


def test_no_loss_never_trips_even_with_no_allocation() -> None:
    state = assess(LIMITS, D(0), None, D(0), DAY)
    assert state.blocked is None
    assert assess(LIMITS, D(0), state, D("0.01"), DAY).blocked is None
    assert assess(LIMITS, D(0), state, D("-0.01"), DAY).halted  # it may lose nothing


@given(
    steps=st.lists(st.tuples(st.integers(0, 2), st.integers(-3000, 3000)), min_size=1, max_size=30)
)
def test_a_bot_that_lost_a_limit_is_always_blocked(steps: list[tuple[int, int]]) -> None:
    state, day, peak = None, DAY, None
    for days, pnl in steps:
        day += timedelta(days=days)
        halted = state is not None and state.halted
        state = assess(LIMITS, CAPITAL, state, D(pnl), day)
        peak = pnl if peak is None else max(peak, pnl)
        assert state.peak_pnl == peak
        if peak - pnl >= 1000 or halted:
            assert state.halted
        if state.lost_today >= 200:
            assert state.blocked is not None


def test_the_day_rolls_over_once() -> None:
    tomorrow = DAY + timedelta(days=1)
    state = assess(LIMITS, CAPITAL, _run("0", "-100"), D(-200), tomorrow)
    assert state == LossState(tomorrow, D(-100), D(0), D(-200))
    state = assess(LIMITS, CAPITAL, state, D(-300), tomorrow)  # same day: still from -100
    assert state.lost_today == 200
    assert state.day_stopped
