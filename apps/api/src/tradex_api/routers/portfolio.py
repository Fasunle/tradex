"""Read endpoints: portfolio, positions, orders, fills, per-bot analytics (spec 010)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from tradex_api import queries
from tradex_api.auth.deps import Ctx, current_session
from tradex_api.routers.common import BotIdQuery, Limit
from tradex_api.schemas import BotAnalyticsOut, FillOut, OrderOut, PortfolioOut, PositionOut

STATE_KEY = "state"  # the engine's snapshot key (tradex_engine.runtime.STATE_KEY)

router = APIRouter(tags=["portfolio"], dependencies=[Depends(current_session)])


def _portfolio(ctx: Ctx) -> PortfolioOut:
    try:
        return queries.portfolio(ctx.snapshots.get(STATE_KEY), ctx.db, ctx.clock.now())
    except queries.EngineStateMissingError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc


@router.get("/portfolio", response_model=PortfolioOut)
def portfolio(ctx: Ctx) -> PortfolioOut:
    """Cash, equity, trading capital, exposure, P&L and positions (from the engine's state)."""
    return _portfolio(ctx)


@router.get("/positions", response_model=list[PositionOut])
def positions(ctx: Ctx, bot_id: BotIdQuery = None) -> list[PositionOut]:
    held = _portfolio(ctx).positions
    return [p for p in held if bot_id is None or p.bot_id == bot_id]


@router.get("/orders", response_model=list[OrderOut])
def orders(
    ctx: Ctx,
    bot_id: BotIdQuery = None,
    order_status: Annotated[str | None, Query(alias="status", pattern=r"^[a-z_]{1,20}$")] = None,
    limit: Limit = 100,
) -> list[OrderOut]:
    return queries.orders(ctx.db, bot_id=bot_id, status=order_status, limit=limit)


@router.get("/fills", response_model=list[FillOut])
def fills(ctx: Ctx, bot_id: BotIdQuery = None, limit: Limit = 100) -> list[FillOut]:
    return queries.fills(ctx.db, bot_id=bot_id, limit=limit)


@router.get("/analytics/bots", response_model=list[BotAnalyticsOut])
def bot_analytics(ctx: Ctx) -> list[BotAnalyticsOut]:
    """Per bot, from fills: trades, win rate, realized P&L, profit factor, max drawdown."""
    return queries.bot_analytics(queries.all_fills(ctx.db))


__all__ = ["STATE_KEY", "router"]
