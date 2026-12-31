from datetime import timedelta
from decimal import Decimal

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tradex_quant.series import PriceSeries
from tradex_quant.strategies import REGISTRY, PullbackMeanReversion, TrendRotation
from tradex_quant.strategy import Direction, MarketContext, Signal, stop_below
from tradex_quant.testing import T0
from tradex_quant.testing import close_series as make_series

TUESDAY = T0 + timedelta(days=1)


def trending(symbol: str, rate: float, n: int = 300) -> PriceSeries:
    return make_series(list(100 * np.exp(rate * np.arange(n))), symbol)


def test_signal_validation_and_stop_helper() -> None:
    s = make_series([1.0])
    with pytest.raises(ValueError, match="strength"):
        Signal(s.ref, Direction.LONG, 1.5, "x", "t")
    with pytest.raises(ValueError, match="horizon"):
        Signal(s.ref, Direction.LONG, 1.0, "x", "t", horizon_bars=0)
    with pytest.raises(ValueError, match="stop"):
        Signal(s.ref, Direction.LONG, 1.0, "x", "t", stop_hint=Decimal(0))
    assert stop_below(100.0, 5.123456789) == Decimal("94.87654321")
    assert stop_below(1.0, 2.0) is None
    assert stop_below(float("nan"), 1.0) is None


def test_trend_rotation_ranks_and_rebalances_weekly() -> None:
    series = {
        s.ref: s
        for s in (
            trending("A", 0.003),
            trending("B", 0.002),
            trending("C", 0.001),
            trending("D", -0.002),
            make_series([1.0] * 50, "SHORT"),
        )
    }
    strat = TrendRotation(top_n=2)
    assert strat.generate(MarketContext(T0, series)) == []  # Monday: no rebalance
    sigs = {s.ref.symbol: s for s in strat.generate(MarketContext(TUESDAY, series))}
    assert sigs["A"].direction is Direction.LONG
    assert sigs["A"].strength == 1.0
    assert sigs["B"].direction is Direction.LONG
    assert sigs["B"].strength == 0.5
    assert sigs["C"].direction is Direction.FLAT
    assert "outside top 2" in sigs["C"].reason
    assert sigs["D"].direction is Direction.FLAT
    assert "SHORT" not in sigs  # not enough history
    assert sigs["A"].stop_hint is not None
    assert sigs["A"].stop_hint < Decimal(str(series[sigs["A"].ref].close[-1]))


def test_mean_reversion_entry_and_exit() -> None:
    up = list(100 * np.exp(0.003 * np.arange(250)))
    dip = make_series([*up, up[-1] * 0.97, up[-1] * 0.94], "DIP")
    rebound = make_series([*up, up[-1] * 0.97, up[-1] * 1.02], "REB")
    downtrend = make_series([*list(100 * np.exp(-0.003 * np.arange(250))), 50.0], "DOWN")
    strat = PullbackMeanReversion()
    sigs = {
        s.ref.symbol: s
        for s in strat.generate(MarketContext(T0, {x.ref: x for x in (dip, rebound, downtrend)}))
    }
    assert sigs["DIP"].direction is Direction.LONG
    assert sigs["DIP"].horizon_bars == 5
    assert 0 < sigs["DIP"].strength <= 1
    assert sigs["REB"].direction is Direction.FLAT
    assert "DOWN" not in sigs or sigs["DOWN"].direction is Direction.FLAT
    assert strat.generate(MarketContext(T0, {dip.ref: dip.head(100)})) == []


def test_registry() -> None:
    assert set(REGISTRY) == {"trend_rotation", "pullback_mr"}


def test_mean_reversion_says_why_it_does_not_buy() -> None:
    up = list(100 * np.exp(0.003 * np.arange(250)))
    dip = make_series([*up, up[-1] * 0.97, up[-1] * 0.94], "DIP")
    down = make_series(list(100 * np.exp(-0.003 * np.arange(250))), "DOWN")
    rising = make_series(up, "UP")
    ctx = MarketContext(T0, {s.ref: s for s in (dip, down, rising, dip.head(100))})
    why = {r.symbol: t for r, t in PullbackMeanReversion().explain(ctx).items()}
    assert why["DOWN"] == "not above its 200-day average, so it doesn't buy"
    assert why["UP"] == "no dip: RSI(2) is 100.0, buys under 10"
    assert why["DIP"] == "needs more than 200 daily prices, has 100"  # the short copy won
    assert PullbackMeanReversion().explain(MarketContext(T0, {dip.ref: dip})) == {}


def test_trend_rotation_says_why_it_does_not_buy() -> None:
    series = {s.ref: s for s in (trending("A", 0.003), trending("D", -0.002))}
    short = make_series([1.0] * 50, "SHORT")
    series[short.ref] = short
    strat = TrendRotation()
    monday = strat.explain(MarketContext(T0, series))
    assert set(monday.values()) == {"it only trades on Tuesdays"}
    assert len(monday) == 3
    why = {r.symbol: t for r, t in strat.explain(MarketContext(TUESDAY, series)).items()}
    assert why == {
        "D": "below trend or negative momentum",
        "SHORT": "needs more than 252 daily prices, has 50",
    }


@settings(max_examples=40, deadline=None)
@given(
    rates=st.lists(st.floats(-0.01, 0.01), min_size=1, max_size=4),
    last=st.floats(0.8, 1.2),
    n=st.integers(1, 300),
    day=st.integers(0, 6),
    name=st.sampled_from(sorted(REGISTRY)),
)
def test_every_instrument_is_a_buy_or_has_a_reason(
    rates: list[float], last: float, n: int, day: int, name: str
) -> None:
    made = []
    for i, rate in enumerate(rates):
        prices = list(100 * np.exp(rate * np.arange(n)))
        made.append(make_series([*prices, prices[-1] * last], f"S{i}"))
    ctx = MarketContext(T0 + timedelta(days=day), {s.ref: s for s in made})
    strat = REGISTRY[name]()
    buys = {s.ref for s in strat.generate(ctx) if s.direction is Direction.LONG}
    reasons = strat.explain(ctx)
    assert buys.isdisjoint(reasons)
    assert buys | set(reasons) == set(ctx.series)
