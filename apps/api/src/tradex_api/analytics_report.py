"""Gathers the data behind ``GET /analytics`` (spec 012 D4) and runs :mod:`tradex_api.analytics`.

Average costs need the whole fill history, so trades are valued over every fill and then
filtered (by bot, market and the date they closed); daily P&L is filtered by day.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from tradex_api import analytics, queries
from tradex_api.bot_health import DayPnl, daily_pnl
from tradex_api.schemas import (
    AnalyticsOut,
    CorrelationOut,
    DayValueOut,
    ExposureOut,
    MonthReturnOut,
    ReturnStatsOut,
    SliceOut,
    TradeStatsOut,
)
from tradex_api.trades import ClosedTrade, closed_trades, realizations
from tradex_db.bot_marks_store import SqlBotMarkStore
from tradex_db.models import Bot, OrderRow


@dataclass(frozen=True, slots=True)
class Filters:
    range: str
    since: date | None
    bot: str | None
    market: str | None


def _limits(db: Engine) -> dict[str, Decimal]:
    """Limit price per limit order (market orders have nothing to slip against)."""
    query = select(OrderRow.client_order_id, OrderRow.limit_price).where(
        OrderRow.order_type == "limit"
    )
    with Session(db) as session:
        return {row[0]: row[1] for row in session.execute(query)}


def _slices(rows: list[analytics.Slice]) -> list[SliceOut]:
    return [SliceOut(key=r.key, pnl=r.pnl, trades=r.trades) for r in rows]


def build(db: Engine, state: dict[str, Any], f: Filters) -> AnalyticsOut:
    with Session(db) as session:
        bots = {b.name: b for b in session.scalars(select(Bot))}
    wanted = {
        name
        for name, b in bots.items()
        if (f.bot is None or name == f.bot)
        and (f.market is None or b.asset_class.value == f.market)
    }
    strategy = {n: b.strategy for n, b in bots.items()}
    market = {n: b.asset_class.value for n, b in bots.items()}

    fills = queries.all_fills(db)
    trades: list[ClosedTrade] = [
        t
        for t in closed_trades(fills, queries.trading_rules(db))
        if t.bot_id in wanted and (f.since is None or t.closed_at.date() >= f.since)
    ]
    limits = _limits(db)
    recent = [
        x for x in fills if x.bot_id in wanted and (f.since is None or x.at.date() >= f.since)
    ]
    slip, slipped = analytics.slippage_bps((x, limits.get(x.client_order_id)) for x in recent)

    realized = defaultdict(list)
    for r in realizations(fills):
        realized[r.fill.bot_id].append(r)
    marks = defaultdict(list)
    for m in SqlBotMarkStore(db).marks():
        if m.bot_id in wanted:
            marks[m.bot_id].append(m)
    days: dict[str, list[DayPnl]] = {
        name: [d for d in daily_pnl(ms, realized[name]) if f.since is None or d.day >= f.since]
        for name, ms in marks.items()
    }
    dated = analytics.combine(d for ds in days.values() for d in ds)
    per_bot = {name: dict(analytics.combine(ds)) for name, ds in days.items()}
    corr = analytics.correlation(per_bot)

    held = [p for p in queries.positions(state) if p.bot_id in wanted]
    return AnalyticsOut(
        range=f.range,
        bot=f.bot,
        market=f.market,
        trades=TradeStatsOut(
            **asdict(analytics.trade_stats(trades)), slippage_bps=slip, slippage_fills=slipped
        ),
        returns=ReturnStatsOut(**asdict(analytics.return_stats([r for _, r in dated]))),
        by_bot=_slices(analytics.attribution(trades, lambda t: t.bot_id)),
        by_strategy=_slices(analytics.attribution(trades, lambda t: strategy.get(t.bot_id, "?"))),
        by_symbol=_slices(analytics.attribution(trades, lambda t: t.symbol)),
        by_market=_slices(analytics.attribution(trades, lambda t: market.get(t.bot_id, "?"))),
        monthly=[MonthReturnOut(month=m, ret=r) for m, r in analytics.monthly(dated)],
        rolling_sharpe=[DayValueOut(day=d, value=v) for d, v in analytics.rolling_sharpe(dated)],
        exposure=[
            ExposureOut(market=e.market, value=e.value, share=e.share)
            for e in analytics.exposure(held)
        ],
        correlation=CorrelationOut(bots=corr[0], matrix=corr[1]) if corr else None,
    )


__all__ = ["Filters", "build"]
