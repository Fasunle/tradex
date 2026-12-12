"""Analytics reads (spec 012): performance metrics (D4) and health against the backtest (D2)."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from tradex_api import analytics_report, bot_health
from tradex_api.auth.deps import Ctx, current_session
from tradex_api.routers.common import BotIdQuery
from tradex_api.routers.portfolio import RANGES, STATE_KEY
from tradex_api.schemas import AnalyticsOut, PortfolioHealthOut

router = APIRouter(prefix="/analytics", tags=["analytics"], dependencies=[Depends(current_session)])


Range = Annotated[Literal["1m", "3m", "1y", "all"], Query()]
Market = Annotated[Literal["crypto", "equity", "fx"] | None, Query()]


@router.get("", response_model=AnalyticsOut)
def analytics(
    ctx: Ctx,
    bot: BotIdQuery = None,
    market: Market = None,
    range: Range = "all",  # noqa: A002  (the public query parameter name)
) -> AnalyticsOut:
    """Trade quality, execution, returns, attribution and chart data, filtered by bot, market
    and range (by when a trade closed). Money as Decimal strings, ratios to 6 places."""
    span = RANGES[range]
    since = (ctx.clock.now() - span).date() if span else None
    state = ctx.snapshots.get(STATE_KEY)
    return analytics_report.build(
        ctx.db,
        state.payload if state else {},
        analytics_report.Filters(range=range, since=since, bot=bot, market=market),
    )


@router.get("/health", response_model=PortfolioHealthOut)
def health(ctx: Ctx) -> PortfolioHealthOut:
    """🟢 as backtested · 🟡 drifting · 🔴 broken · ⚪ not enough data, per bot and per market,
    with a suggested action; plus drawdown and today's P&L against your limits. Suggestions only."""
    return bot_health.health(ctx.db, ctx.snapshots, ctx.snapshots.get(STATE_KEY))


__all__ = ["router"]
