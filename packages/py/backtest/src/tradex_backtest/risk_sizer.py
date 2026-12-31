"""Backtest sizing through the real risk engine, so backtests size exactly like paper and live.

The simulator plays one bot that owns the whole account. Breakers are evaluated on every entry
from the equity the sizer sees (peak, start of day, start of ISO week); a tripped kill switch
blocks new entries for the rest of the run (flattening is the orchestrator's job in paper/live,
Day 9; in a backtest existing positions keep their stops).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

import numpy as np

from tradex_backtest.sizing import SizingInput
from tradex_core.market import InstrumentRef, InstrumentSpec
from tradex_quant import indicators as ind
from tradex_quant.series import PriceSeries
from tradex_risk.bots import Bot
from tradex_risk.breakers import Breakers
from tradex_risk.engine import RiskEngine
from tradex_risk.limits import PRESETS, LossLimits, RiskLevel, RiskProfile
from tradex_risk.model import Decision, Holding, Intent, MarketInfo, Portfolio, Proposal

BOT_ID = "backtest"
VOL_WINDOW = 20
ADV_WINDOW = 20


def market_info(
    hist: PriceSeries, spec: InstrumentSpec | None, price: Decimal, as_of: datetime
) -> MarketInfo:
    """What the risk engine needs about one instrument, from its price history. Shared by the
    backtest sizer and the paper/live engine, so both size from the same numbers."""
    vol = ind.realized_vol(hist.close, VOL_WINDOW, hist.periods_per_year)
    last_vol = float(vol[-1]) if len(vol) else float("nan")
    dollar = hist.close[-ADV_WINDOW:] * hist.volume[-ADV_WINDOW:]
    adv = float(np.mean(dollar)) if len(dollar) >= ADV_WINDOW else float("nan")
    return MarketInfo(
        spec=spec,
        last_price=price,
        last_price_at=as_of,
        now=as_of,
        annual_volatility=last_vol if np.isfinite(last_vol) else None,
        avg_dollar_volume=Decimal(str(adv)) if np.isfinite(adv) else None,
    )


@dataclass(slots=True)
class _Baselines:
    peak: Decimal | None = None
    day: tuple[object, Decimal] | None = None  # (date, equity at its first decision)
    week: tuple[object, Decimal] | None = None  # ((iso year, week), equity)

    def update(self, as_of: datetime, equity: Decimal) -> tuple[Decimal, Decimal, Decimal]:
        self.peak = equity if self.peak is None else max(self.peak, equity)
        day_key = as_of.date()
        if self.day is None or self.day[0] != day_key:
            self.day = (day_key, equity)
        iso = as_of.isocalendar()
        week_key = (iso.year, iso.week)
        if self.week is None or self.week[0] != week_key:
            self.week = (week_key, equity)
        return self.peak, self.day[1], self.week[1]


@dataclass(slots=True)
class RiskEngineSizer:
    """``Sizer`` backed by ``RiskEngine``. Rejected proposals size to 0 and are recorded."""

    profile: RiskProfile = field(default_factory=lambda: PRESETS[RiskLevel.MODERATE])
    trading_capital: Decimal | None = None  # None = the whole equity is tradable
    breakers: Breakers = field(default_factory=Breakers)
    limits: LossLimits | None = None  # the bot's own loss limits (spec 015)
    decisions: list[tuple[InstrumentRef, Decision]] = field(default_factory=list)
    _baselines: _Baselines = field(default_factory=_Baselines)

    def size(self, request: SizingInput) -> Decimal:
        if request.as_of is None or request.history is None or request.equity <= 0:
            return Decimal(0)
        engine = RiskEngine(self.profile)
        capital = self.trading_capital if self.trading_capital is not None else request.equity
        peak, day, week = self._baselines.update(request.as_of, request.equity)
        holdings = tuple(
            Holding(BOT_ID, ref, qty, value) for ref, (qty, value) in request.holdings.items()
        )
        portfolio = Portfolio(
            equity=request.equity,
            cash=max(Decimal(0), request.cash - request.pending_cash),
            trading_capital=capital,
            peak_equity=peak,
            day_start_equity=day,
            week_start_equity=week,
            holdings=holdings,
        )
        bot = Bot(
            BOT_ID,
            request.signal.strategy_id,
            frozenset({request.signal.ref.asset_class}),
            capital,
            self.profile.max_open_positions,
            limits=self.limits,
        )
        proposal = Proposal(
            BOT_ID,
            request.signal.ref,
            Intent.ENTRY,
            request.price,
            stop=request.signal.stop_hint,
            strength=Decimal(str(request.signal.strength)),
            regime_multiplier=Decimal(str(request.regime.exposure_multiplier)),
        )
        market = market_info(request.history, request.spec, request.price, request.as_of)
        status = self.breakers.evaluate(portfolio, self.profile)
        decision = engine.evaluate(proposal, portfolio, market, bot, status)
        self.decisions.append((request.signal.ref, decision))
        return decision.quantity
