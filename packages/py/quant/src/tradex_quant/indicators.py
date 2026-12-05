"""Technical indicators on float arrays. Warm-up values are NaN.

Every indicator is causal: the value at index ``t`` depends only on inputs ``<= t`` (tested by
comparing full-series results with results on truncated input).
"""

from __future__ import annotations

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from tradex_quant.series import FloatArray


def _check(n: int) -> None:
    if n < 1:
        raise ValueError("window must be >= 1")


def _nan_like(x: FloatArray) -> FloatArray:
    return np.full(x.shape, np.nan, dtype=np.float64)


def sma(x: FloatArray, n: int) -> FloatArray:
    """Simple moving average over ``n`` values."""
    _check(n)
    out = _nan_like(x)
    if len(x) >= n:
        out[n - 1 :] = sliding_window_view(x, n).mean(axis=1)
    return out


def ema(x: FloatArray, n: int) -> FloatArray:
    """Exponential moving average (alpha = 2/(n+1)), seeded with the SMA of the first ``n``."""
    _check(n)
    out = _nan_like(x)
    if len(x) < n:
        return out
    alpha = 2.0 / (n + 1)
    out[n - 1] = x[:n].mean()
    for i in range(n, len(x)):
        out[i] = alpha * x[i] + (1 - alpha) * out[i - 1]
    return out


def _wilder(values: FloatArray, n: int, start: int) -> FloatArray:
    """Wilder smoothing: seed with the mean of ``values[start-n+1 .. start]``, then recursive."""
    out = _nan_like(values)
    if len(values) <= start:
        return out
    out[start] = values[start - n + 1 : start + 1].mean()
    for i in range(start + 1, len(values)):
        out[i] = (out[i - 1] * (n - 1) + values[i]) / n
    return out


def rsi(close: FloatArray, n: int = 14) -> FloatArray:
    """Relative Strength Index (Wilder), 0..100. First value at index ``n``."""
    _check(n)
    if len(close) <= n:
        return _nan_like(close)
    change = np.diff(close, prepend=np.nan)
    gains = np.where(change > 0, change, 0.0)
    losses = np.where(change < 0, -change, 0.0)
    avg_gain = _wilder(gains, n, n)
    avg_loss = _wilder(losses, n, n)
    out = _nan_like(close)
    valid = ~np.isnan(avg_gain)
    g, lo = avg_gain[valid], avg_loss[valid]
    # No losses -> 100; no movement at all -> 50 (neutral).
    with np.errstate(divide="ignore", invalid="ignore"):
        rs_val = np.where(lo > 0, 100.0 - 100.0 / (1.0 + g / lo), np.where(g > 0, 100.0, 50.0))
    out[valid] = rs_val
    return out


def atr(high: FloatArray, low: FloatArray, close: FloatArray, n: int = 14) -> FloatArray:
    """Average True Range (Wilder). First value at index ``n - 1``."""
    _check(n)
    prev_close = np.concatenate(([np.nan], close[:-1]))
    tr = np.fmax(high - low, np.fmax(np.abs(high - prev_close), np.abs(low - prev_close)))
    return _wilder(tr, n, n - 1)


def rolling_std(x: FloatArray, n: int) -> FloatArray:
    """Sample standard deviation over ``n`` values (ddof=1)."""
    if n < 2:  # noqa: PLR2004
        raise ValueError("std window must be >= 2")
    out = _nan_like(x)
    if len(x) >= n:
        out[n - 1 :] = sliding_window_view(x, n).std(axis=1, ddof=1)
    return out


def zscore(x: FloatArray, n: int) -> FloatArray:
    """How many rolling standard deviations ``x`` is from its rolling mean (0 when flat)."""
    mean, std = sma(x, n), rolling_std(x, n)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(std > 0, (x - mean) / std, np.where(np.isnan(std), np.nan, 0.0))


def pct_return(x: FloatArray, n: int) -> FloatArray:
    """Return over the last ``n`` bars: x[t] / x[t-n] - 1."""
    _check(n)
    out = _nan_like(x)
    if len(x) > n:
        out[n:] = x[n:] / x[:-n] - 1.0
    return out


def momentum(close: FloatArray, lookback: int, skip: int) -> FloatArray:
    """Return from ``lookback`` bars ago to ``skip`` bars ago (12-1 momentum: 252, 21)."""
    if not 0 <= skip < lookback:
        raise ValueError("need 0 <= skip < lookback")
    out = _nan_like(close)
    if len(close) > lookback:
        out[lookback:] = (
            close[lookback - skip : len(close) - skip] / close[: len(close) - lookback] - 1.0
        )
    return out


def log_returns(close: FloatArray) -> FloatArray:
    out = _nan_like(close)
    out[1:] = np.log(close[1:] / close[:-1])
    return out


def realized_vol(close: FloatArray, n: int, periods_per_year: int) -> FloatArray:
    """Annualized volatility of log returns over the last ``n`` returns."""
    lr = log_returns(close)
    out = _nan_like(close)
    if len(close) > n:
        out[n:] = rolling_std(lr[1:], n)[n - 1 :] * np.sqrt(periods_per_year)
    return out


def ma_slope(x: FloatArray, n: int, lag: int) -> FloatArray:
    """Relative change of the ``n``-bar SMA over ``lag`` bars."""
    return pct_return(sma(x, n), lag)
