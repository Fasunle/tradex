from datetime import timedelta
from decimal import Decimal

import numpy as np
import pytest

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
