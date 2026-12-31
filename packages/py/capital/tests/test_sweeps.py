from decimal import Decimal

import pytest

from tradex_capital.sweeps import (
    DrawdownShrink,
    SweepPlan,
    SweepRules,
    floor_cents,
    plan_after_trade,
)

D = Decimal


def plan(rules: SweepRules, **kw: str) -> SweepPlan:
    args = {
        "pnl": "0",
        "cumulative_before": "0",
        "realized_peak": "0",
        "trading_after_pnl": "1000",
        "trading_peak": "1000",
    }
    args.update(kw)
    return plan_after_trade(rules, **{k: D(v) for k, v in args.items()})


def test_per_trade_lock() -> None:
    p = plan(SweepRules(per_trade_lock=D("0.5")), pnl="100", trading_after_pnl="1100")
    assert p == SweepPlan(lock=D(50))
    assert p.total == D(50)


def test_losses_never_lock() -> None:
    assert plan(SweepRules(per_trade_lock=D("0.5")), pnl="-100").total == 0


def test_high_water_mark_only_sweeps_new_highs() -> None:
    rules = SweepRules(per_trade_lock=D("0.5"))
    # down 300 from a realized peak of 500; a +400 trade only makes 100 of new profit
    p = plan(rules, pnl="400", cumulative_before="200", realized_peak="500")
    assert p.lock == D(50)
    # still under the peak: nothing eligible
    assert plan(rules, pnl="100", cumulative_before="200", realized_peak="500").lock == 0
    off = SweepRules(per_trade_lock=D("0.5"), high_water_mark=False)
    assert plan(off, pnl="100", cumulative_before="200", realized_peak="500").lock == D(50)


def test_capital_ceiling() -> None:
    rules = SweepRules(per_trade_lock=D("0.5"), capital_ceiling=D(1000))
    p = plan(rules, pnl="200", trading_after_pnl="1200")
    assert p == SweepPlan(lock=D(100), ceiling=D(100))
    assert plan(SweepRules(capital_ceiling=D(5000))).total == 0


def test_drawdown_shrink() -> None:
    rules = SweepRules(drawdown_shrink=DrawdownShrink(D("0.15"), D(700)))
    p = plan(rules, pnl="-150", trading_after_pnl="850", trading_peak="1000")
    assert p.shrink == D(150)
    assert plan(rules, pnl="-100", trading_after_pnl="900", trading_peak="1000").total == 0
    # already at or below the new cap: nothing to lock
    assert plan(rules, trading_after_pnl="600", trading_peak="1000").total == 0
    assert plan(rules, trading_after_pnl="0", trading_peak="0").total == 0


def test_minimum_sweep_and_rounding_down() -> None:
    rules = SweepRules(per_trade_lock=D("0.333"), minimum_sweep=D(10))
    assert plan(rules, pnl="20", trading_after_pnl="1020").total == 0  # 6.66 < 10
    assert plan(rules, pnl="100", trading_after_pnl="1100").lock == D("33.30")
    assert floor_cents(D("1.239")) == D("1.23")


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"per_trade_lock": D("1.1")}, "per_trade_lock must be within 0..1"),
        ({"per_trade_lock": D("-0.1")}, "per_trade_lock must be within 0..1"),
        ({"capital_ceiling": D(-1)}, "capital_ceiling must be >= 0"),
        ({"minimum_sweep": D(-1)}, "minimum_sweep must be >= 0"),
    ],
)
def test_rule_validation(kwargs: dict[str, Decimal], message: str) -> None:
    with pytest.raises(ValueError, match=r"\w") as err:
        SweepRules(**kwargs)  # type: ignore[arg-type]
    assert str(err.value) == message


@pytest.mark.parametrize(
    ("threshold", "cap", "message"),
    [
        (D(0), D(1), "threshold must be within (0, 1)"),
        (D(1), D(1), "threshold must be within (0, 1)"),
        (D("0.1"), D(-1), "new_cap must be >= 0"),
    ],
)
def test_shrink_validation(threshold: Decimal, cap: Decimal, message: str) -> None:
    with pytest.raises(ValueError, match=r"\w") as err:
        DrawdownShrink(threshold, cap)
    assert str(err.value) == message


def test_zero_caps_lock_everything() -> None:
    assert plan(SweepRules(capital_ceiling=D(0))).ceiling == D(1000)
    shrink = SweepRules(drawdown_shrink=DrawdownShrink(D("0.15"), D(0)))
    assert plan(shrink, trading_after_pnl="800").shrink == D(800)


def test_ceiling_and_shrink_together_never_lock_the_same_money_twice() -> None:
    rules = SweepRules(capital_ceiling=D(1000), drawdown_shrink=DrawdownShrink(D("0.15"), D(700)))
    p = plan(rules, trading_after_pnl="1200", trading_peak="2000")
    assert p == SweepPlan(ceiling=D(200), shrink=D(300))  # 1200 - 500 = the new cap


def test_small_profits_lock_and_losses_dont_even_without_high_water_mark() -> None:
    assert plan(SweepRules(per_trade_lock=D("0.5")), pnl="0.50").lock == D("0.25")
    off = SweepRules(per_trade_lock=D("0.5"), high_water_mark=False)
    assert plan(off, pnl="-100").lock == 0


def test_a_sweep_exactly_at_the_minimum_happens() -> None:
    rules = SweepRules(per_trade_lock=D("0.5"), minimum_sweep=D(10))
    assert plan(rules, pnl="20").lock == D(10)
