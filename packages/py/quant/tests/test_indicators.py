import math
from collections.abc import Callable

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tradex_quant import indicators as ind
from tradex_quant.series import FloatArray

X = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0])


def nan_eq(a: FloatArray, b: FloatArray) -> bool:
    return bool(np.allclose(a, b, equal_nan=True))


def test_sma_and_ema() -> None:
    assert nan_eq(ind.sma(X, 3), np.array([np.nan, np.nan, 2, 3, 4, 5]))
    e = ind.ema(X, 3)  # alpha 0.5, seed 2
    assert nan_eq(e, np.array([np.nan, np.nan, 2, 3, 4, 5]))
    assert nan_eq(ind.ema(np.array([2.0, 2.0, 8.0]), 2), np.array([np.nan, 2.0, 6.0]))
    assert np.isnan(ind.sma(X[:2], 3)).all()
    assert np.isnan(ind.ema(X[:2], 3)).all()
    with pytest.raises(ValueError, match="window"):
        ind.sma(X, 0)


def test_rsi_known_values() -> None:
    up = np.arange(1.0, 20.0)
    assert ind.rsi(up, 14)[-1] == 100.0
    flat = np.full(20, 5.0)
    assert ind.rsi(flat, 14)[-1] == 50.0
    down = np.arange(20.0, 1.0, -1)
    assert ind.rsi(down, 14)[-1] == 0.0
    # RSI(2) of [1, 2, 1]: avg gain 0.5, avg loss 0.5 -> 50
    assert ind.rsi(np.array([1.0, 2.0, 1.0]), 2)[-1] == pytest.approx(50.0)
    assert np.isnan(ind.rsi(np.array([1.0, 2.0]), 2)).all()


def test_atr() -> None:
    h = np.array([10.0, 11.0, 12.0])
    lo = np.array([9.0, 10.0, 10.0])
    c = np.array([9.5, 10.5, 11.0])
    a = ind.atr(h, lo, c, 2)
    # TR: [1, 1.5 (11-9.5), 2]; seed mean(1,1.5)=1.25; next (1.25*1+2)/2=1.625
    assert nan_eq(a, np.array([np.nan, 1.25, 1.625]))


def test_zscore_std_returns() -> None:
    z = ind.zscore(np.array([1.0, 1.0, 1.0, 4.0]), 3)
    assert z[2] == 0.0  # flat window
    assert z[3] == pytest.approx((4 - 2) / math.sqrt(3))
    with pytest.raises(ValueError, match="std"):
        ind.rolling_std(X, 1)
    assert nan_eq(ind.pct_return(X, 2), np.array([np.nan, np.nan, 2, 1, 2 / 3, 0.5]))
    assert np.isnan(ind.pct_return(X[:2], 2)).all()
    assert np.isnan(ind.rolling_std(X[:2], 3)).all()


def test_momentum_and_slope() -> None:
    m = ind.momentum(X, 4, 1)  # x[t-1]/x[t-4]-1
    assert nan_eq(m, np.array([np.nan] * 4 + [4 / 1 - 1, 5 / 2 - 1]))
    with pytest.raises(ValueError, match="skip"):
        ind.momentum(X, 3, 3)
    assert np.isnan(ind.momentum(X[:3], 4, 1)).all()
    s = ind.ma_slope(X, 2, 1)
    assert s[-1] == pytest.approx(5.5 / 4.5 - 1)


def test_realized_vol() -> None:
    constant_growth = 100 * np.exp(0.01 * np.arange(30))
    v = ind.realized_vol(constant_growth, 10, 365)
    assert v[-1] == pytest.approx(0.0, abs=1e-9)
    assert np.isnan(v[:10]).all()
    assert np.isnan(ind.realized_vol(constant_growth[:5], 10, 365)).all()


prices = st.lists(st.floats(1.0, 1000.0, allow_nan=False), min_size=5, max_size=60)


@settings(max_examples=40, deadline=None)
@given(prices, st.integers(1, 30))
def test_indicators_never_look_ahead(values: list[float], cut: int) -> None:
    """Values up to index k must not change when later data is appended."""
    x = np.array(values)
    k = min(cut, len(x))
    h, lo = x * 1.01, x * 0.99
    fns: list[Callable[[FloatArray, FloatArray, FloatArray], FloatArray]] = [
        lambda a, hh, ll: ind.sma(a, 3),
        lambda a, hh, ll: ind.ema(a, 3),
        lambda a, hh, ll: ind.rsi(a, 2),
        lambda a, hh, ll: ind.atr(hh, ll, a, 3),
        lambda a, hh, ll: ind.zscore(a, 3),
        lambda a, hh, ll: ind.momentum(a, 4, 1),
        lambda a, hh, ll: ind.realized_vol(a, 3, 365),
    ]
    for fn in fns:
        full = fn(x, h, lo)[:k]
        part = fn(x[:k], h[:k], lo[:k])
        assert nan_eq(full, part)
