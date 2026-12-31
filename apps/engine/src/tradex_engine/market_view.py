"""``StoreMarketView``: what the trading cycle sees in paper/live (spec 009).

- Bars from the database (the same series the backtest uses), the regime from a benchmark.
- Prices from a live feed (latest trade); if the feed fails, the last stored close with its own
  timestamp, so the risk engine's freshness check decides (fail closed).
- Volatility and liquidity through ``tradex_backtest.risk_sizer.market_info``, the function the
  backtest sizer uses, so paper sizes like the backtest.
- The portfolio from our own orders + the broker's cash, with peak/day/week equity marks.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Protocol

from tradex_backtest.risk_sizer import market_info
from tradex_core.clock import Clock
from tradex_core.market import InstrumentRef, InstrumentSpec, Timeframe
from tradex_db.bar_store import SqlBarStore, UnknownInstrumentError
from tradex_execution.broker import Broker
from tradex_execution.oms import OrderStore
from tradex_orchestrator.snapshot import EquityMarks, holdings, snapshot
from tradex_quant.regime import RISK_ON, Regime, RegimeModel, RegimeState
from tradex_quant.series import PriceSeries
from tradex_quant.strategy import MarketContext
from tradex_risk.model import MarketInfo, Portfolio

LOOKBACK = timedelta(days=420)  # 200-day averages need ~290 calendar days; keep a margin

log = logging.getLogger("tradex.market")


class PriceFeed(Protocol):
    def latest_price(self, ref: InstrumentRef) -> tuple[Decimal, datetime]: ...


@dataclass
class EquityTracker:
    """Peak, start-of-day and start-of-ISO-week equity (UTC), like the backtest sizer."""

    peak: Decimal | None = None
    day: tuple[object, Decimal] | None = None
    week: tuple[object, Decimal] | None = None

    def marks(self, at: datetime, equity: Decimal) -> EquityMarks:
        self.peak = equity if self.peak is None else max(self.peak, equity)
        if self.day is None or self.day[0] != at.date():
            self.day = (at.date(), equity)
        week_key = at.isocalendar()[:2]
        if self.week is None or self.week[0] != week_key:
            self.week = (week_key, equity)
        return EquityMarks(self.peak, self.day[1], self.week[1])


class StoreMarketView:
    def __init__(
        self,
        bars: SqlBarStore,
        prices: PriceFeed,
        clock: Clock,
        *,
        universe: Mapping[str, Sequence[InstrumentRef]],
        specs: Mapping[InstrumentRef, InstrumentSpec],
        orders: OrderStore,
        broker: Broker,
        trading_capital: Callable[[], Decimal],
        benchmark: InstrumentRef | None = None,
        timeframe: Timeframe = Timeframe.D1,
    ) -> None:
        self._bars = bars
        self._prices = prices
        self._clock = clock
        self._universe = universe
        self._specs = specs
        self._orders = orders
        self._broker = broker
        self._capital = trading_capital
        self._benchmark = benchmark
        self._timeframe = timeframe
        self._equity = EquityTracker()
        self._regime = RegimeModel()

    def set_universe(self, universe: Mapping[str, Sequence[InstrumentRef]]) -> None:
        """After bots were added or removed: what each one trades."""
        self._universe = universe

    def _series(self, ref: InstrumentRef, as_of: datetime) -> PriceSeries | None:
        try:
            rows = self._bars.read_bars(ref, self._timeframe, as_of - LOOKBACK, as_of)
        except UnknownInstrumentError:  # not stored: no data, so no trade (fail closed)
            return None
        return PriceSeries.from_bars(ref, self._timeframe, rows) if rows else None

    def context(self, bot_id: str, as_of: datetime) -> MarketContext:
        series = {
            ref: s
            for ref in self._universe.get(bot_id, ())
            if (s := self._series(ref, as_of)) is not None
        }
        regime = RISK_ON
        if self._benchmark is not None:
            bench = self._series(self._benchmark, as_of)
            regime = (
                self._regime.evaluate(bench)
                if bench is not None
                else RegimeState(  # unknown regime = the cautious one (like RegimeModel)
                    Regime.RISK_OFF, self._regime.risk_off_multiplier, ("no benchmark bars",)
                )
            )
        return MarketContext(as_of, series, regime)

    def live_price(self, ref: InstrumentRef) -> tuple[Decimal, datetime] | None:
        """The feed's latest trade, or None if the feed fails (any failure)."""
        try:
            return self._prices.latest_price(ref)
        except Exception as exc:
            log.warning("price_feed_failed", extra={"symbol": ref.symbol, "error": str(exc)})
            return None

    def price(self, ref: InstrumentRef) -> tuple[Decimal, datetime] | None:
        """The live price, else the last close; the risk engine judges its age."""
        live = self.live_price(ref)
        if live is not None:
            return live
        series = self._series(ref, self._clock.now())
        if series is None:
            return None
        last = series.bars[-1]
        return last.close, last.ts

    def market(self, ref: InstrumentRef) -> MarketInfo:
        now = self._clock.now()
        series = self._series(ref, now)
        quote = self.price(ref)
        if series is None or quote is None:
            raise LookupError(f"no market data for {ref}")
        price, at = quote
        return replace(market_info(series, self._specs.get(ref), price, now), last_price_at=at)

    def portfolio(self) -> Portfolio:
        orders = self._orders.orders()
        held = {o.request.ref for o in orders if o.filled_quantity}
        prices = {ref: q[0] for ref in held if (q := self.price(ref)) is not None}
        cash = self._broker.account().cash
        equity = cash + sum(
            (q * prices.get(ref, Decimal(0)) for (_, ref), q in holdings(orders).items()),
            Decimal(0),
        )
        return snapshot(
            orders,
            cash=cash,
            prices=prices,
            trading_capital=self._capital(),
            marks=self._equity.marks(self._clock.now(), equity),
            specs=self._specs,
        )
