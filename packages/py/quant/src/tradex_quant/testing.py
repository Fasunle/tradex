"""Test utilities shared by the quant and backtest test suites (and future strategy tests):
synthetic price series and a scripted strategy. Not used by production code."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from tradex_core.market import AssetClass, Bar, InstrumentRef, Timeframe
from tradex_quant.series import PriceSeries
from tradex_quant.strategy import Direction, MarketContext, Signal

T0 = datetime(2024, 1, 1, tzinfo=UTC)  # a Monday
DAY = timedelta(days=1)

OHLC = tuple[str, str, str, str]


def ohlc_series(
    ohlc: Sequence[OHLC],
    symbol: str = "BTC/USD",
    asset_class: AssetClass = AssetClass.CRYPTO,
    start: datetime = T0,
    volume: str = "100",
) -> PriceSeries:
    """Daily series from exact OHLC strings, one bar per day from ``start``."""
    ref = InstrumentRef(symbol, "test", asset_class)
    bars = [
        Bar(start + i * DAY, Decimal(o), Decimal(h), Decimal(lo), Decimal(c), Decimal(volume))
        for i, (o, h, lo, c) in enumerate(ohlc)
    ]
    return PriceSeries.from_bars(ref, Timeframe.D1, bars)


def close_series(
    closes: Sequence[float],
    symbol: str = "AAA",
    asset_class: AssetClass = AssetClass.CRYPTO,
    volumes: Sequence[float] | None = None,
    spread: float = 0.01,
) -> PriceSeries:
    """Daily series from closes; each bar opens at the previous close, high/low ±``spread``."""
    ref = InstrumentRef(symbol, "test", asset_class)
    bars = []
    prev = closes[0]
    for i, c in enumerate(closes):
        hi, lo = max(prev, c) * (1 + spread), min(prev, c) * (1 - spread)
        v = volumes[i] if volumes is not None else 1000.0
        o, h, low, close = (Decimal(str(round(x, 6))) for x in (prev, hi, lo, c))
        bars.append(Bar(T0 + i * DAY, o, h, low, close, Decimal(str(v))))
        prev = c
    return PriceSeries.from_bars(ref, Timeframe.D1, bars)


def flat_ohlc(n: int, price: str = "100") -> list[OHLC]:
    return [(price, price, price, price)] * n


class ScriptedStrategy:
    """Emits whatever ``plan(ctx)`` returns and records every context it saw."""

    id = "scripted"

    def __init__(self, plan: Callable[[MarketContext], list[Signal]]) -> None:
        self.plan = plan
        self.seen: list[MarketContext] = []

    def generate(self, ctx: MarketContext) -> list[Signal]:
        self.seen.append(ctx)
        return self.plan(ctx)


def long_signal(
    ref: InstrumentRef, *, stop_hint: Decimal | None = None, horizon_bars: int | None = None
) -> Signal:
    return Signal(ref, Direction.LONG, 1.0, "test", "scripted", horizon_bars, stop_hint)


def flat_signal(ref: InstrumentRef) -> Signal:
    return Signal(ref, Direction.FLAT, 0.0, "test", "scripted")
