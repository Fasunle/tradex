import math

import numpy as np
import pytest

from tradex_core.market import AssetClass
from tradex_quant.factors import composite_scores, percentile_ranks, raw_factors
from tradex_quant.regime import Regime, RegimeModel
from tradex_quant.testing import close_series as make_series


def test_percentile_ranks() -> None:
    assert percentile_ranks({"a": 1.0, "b": 3.0, "c": 2.0}) == {"a": 0.0, "c": 50.0, "b": 100.0}
    assert percentile_ranks({"a": 1.0, "b": 1.0, "c": 2.0}) == {"a": 25.0, "b": 25.0, "c": 100.0}
    assert percentile_ranks({"a": math.nan, "b": 2.0}) == {"b": 50.0}
    assert percentile_ranks({"a": math.nan}) == {}


def test_raw_factors_need_history_and_rank_trending_higher() -> None:
    short = raw_factors(make_series([1.0] * 10))
    assert math.isnan(short["momentum"])
    assert math.isnan(short["trend"])
    up = make_series(list(100 * np.exp(0.002 * np.arange(300))), "UP")
    down = make_series(list(100 * np.exp(-0.002 * np.arange(300))), "DN")
    flat_vol = make_series([100.0] * 300, "FLAT", volumes=[0.0] * 300)
    raws = {s.ref: raw_factors(s, benchmark=up) for s in (up, down, flat_vol)}
    assert raws[up.ref]["momentum"] > 0 > raws[down.ref]["momentum"]
    assert raws[up.ref]["relative_strength"] == pytest.approx(0.0)
    assert raws[flat_vol.ref]["volume"] == 0.0
    assert math.isnan(raws[flat_vol.ref]["vol_adjusted"])  # zero volatility
    scores = composite_scores(raws)
    assert scores[up.ref].composite > scores[down.ref].composite
    assert composite_scores({"x": {"momentum": math.nan}}) == {}


def test_volatile_names_are_penalized() -> None:
    raws = {f"s{i}": {"momentum": 0.1, "volatility": float(i)} for i in range(11)}
    scores = composite_scores(raws, {"momentum": 1.0})
    assert scores["s10"].penalty == pytest.approx(20.0)
    assert scores["s0"].penalty == 0.0
    assert scores["s10"].composite < scores["s0"].composite


def test_regime() -> None:
    model = RegimeModel(trend_ma=50, vol_window=20)
    calm_up = make_series(list(100 * np.exp(0.001 * np.arange(120))), asset_class=AssetClass.EQUITY)
    assert model.evaluate(calm_up).regime is Regime.RISK_ON
    down = make_series(list(100 * np.exp(-0.001 * np.arange(120))))
    state = model.evaluate(down)
    assert state.regime is Regime.RISK_OFF
    assert state.exposure_multiplier == 0.5
    rng = np.random.default_rng(7)
    wild = make_series(list(100 * np.exp(np.cumsum(0.003 + rng.normal(0, 0.08, 120)))))
    assert any("volatility" in r for r in model.evaluate(wild).reasons)
    assert "not enough" in model.evaluate(make_series([1.0] * 10)).reasons[0]
    assert "not enough" in model.evaluate(make_series([1.0]).head(0)).reasons[0]
