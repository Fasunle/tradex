"""Factories for risk-engine tests (also used by backtest tests). Not used in production."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from tradex_core.market import AssetClass, InstrumentRef, InstrumentSpec
from tradex_risk.bots import Bot, BotBook
from tradex_risk.model import Holding, Intent, MarketInfo, Portfolio, Proposal

NOW = datetime(2026, 6, 1, 14, 0, tzinfo=UTC)
D = Decimal


def ref(symbol: str = "AAPL", asset_class: AssetClass = AssetClass.EQUITY) -> InstrumentRef:
    return InstrumentRef(symbol, "alpaca", asset_class)


def crypto(symbol: str = "BTC/USD") -> InstrumentRef:
    return ref(symbol, AssetClass.CRYPTO)


def spec(
    r: InstrumentRef | None = None,
    *,
    lot: str = "1",
    tick: str = "0.01",
    min_qty: str | None = None,
    min_notional: str | None = None,
) -> InstrumentSpec:
    return InstrumentSpec(
        r or ref(),
        "USD",
        D(tick),
        D(lot),
        D(min_notional) if min_notional else None,
        D(min_qty) if min_qty else None,
    )


def portfolio(
    equity: str = "100000",
    *,
    cash: str | None = None,
    capital: str | None = None,
    peak: str | None = None,
    day: str | None = None,
    week: str | None = None,
    holdings: tuple[Holding, ...] = (),
    orders_today: int = 0,
    open_orders: frozenset[InstrumentRef] = frozenset(),
) -> Portfolio:
    return Portfolio(
        equity=D(equity),
        cash=D(cash if cash is not None else equity),
        trading_capital=D(capital if capital is not None else equity),
        peak_equity=D(peak or equity),
        day_start_equity=D(day or equity),
        week_start_equity=D(week or equity),
        holdings=holdings,
        open_order_refs=open_orders,
        orders_today=orders_today,
    )


def market(
    r: InstrumentRef | None = None,
    *,
    price: str = "100",
    vol: float | None = 0.10,
    adv: str | None = "1000000000",
    age_seconds: int = 60,
    lot: str = "1",
    known_rules: bool = True,
    min_qty: str | None = None,
    min_notional: str | None = None,
) -> MarketInfo:
    return MarketInfo(
        spec=spec(r, lot=lot, min_qty=min_qty, min_notional=min_notional) if known_rules else None,
        last_price=D(price),
        last_price_at=NOW - timedelta(seconds=age_seconds),
        now=NOW,
        annual_volatility=vol,
        avg_dollar_volume=D(adv) if adv is not None else None,
    )


def bot(
    bot_id: str = "b1",
    *,
    allocation: str = "100000",
    max_positions: int = 10,
    classes: frozenset[AssetClass] = frozenset({AssetClass.EQUITY, AssetClass.CRYPTO}),
    risk_per_trade: str | None = None,
    paused: bool = False,
) -> Bot:
    return Bot(
        bot_id,
        "trend_rotation",
        classes,
        D(allocation),
        max_positions,
        D(risk_per_trade) if risk_per_trade else None,
        paused,
    )


def book(*bots: Bot, capital: str = "100000") -> BotBook:
    return BotBook(D(capital), bots or (bot(),))


def entry(
    r: InstrumentRef | None = None,
    *,
    bot_id: str = "b1",
    price: str = "100",
    stop: str | None = "95",
    strength: str = "1",
    regime: str = "1",
    cluster: str | None = None,
    **kwargs: object,
) -> Proposal:
    return Proposal(
        bot_id,
        r or ref(),
        Intent.ENTRY,
        D(price),
        D(stop) if stop else None,
        D(strength),
        regime_multiplier=D(regime),
        cluster=cluster,
        **kwargs,  # type: ignore[arg-type]
    )


def exit_(
    r: InstrumentRef | None = None, *, bot_id: str = "b1", qty: str | None = None
) -> Proposal:
    return Proposal(
        bot_id,
        r or ref(),
        Intent.EXIT,
        D("100"),
        exit_quantity=D(qty) if qty else None,
    )


def holding(
    r: InstrumentRef | None = None, *, bot_id: str = "b1", qty: str = "10", value: str = "1000"
) -> Holding:
    return Holding(bot_id, r or ref(), D(qty), D(value))
