"""Read endpoints: portfolio, positions, orders, fills, per-bot analytics (spec 010)."""

from __future__ import annotations

from datetime import timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Annotated, Final, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status

from tradex_api import history, queries
from tradex_api.auth.deps import Ctx, current_session
from tradex_api.routers.common import BotIdQuery, Limit
from tradex_api.schemas import (
    BotAnalyticsOut,
    FillOut,
    GoalProgressOut,
    HistoryPointOut,
    HistorySummaryOut,
    OrderOut,
    PortfolioHistoryOut,
    PortfolioOut,
    PositionOut,
)
from tradex_db.equity_store import SqlEquityStore
from tradex_db.paper_test import TEST_BOT

STATE_KEY = "state"  # the engine's snapshot key (tradex_engine.runtime.STATE_KEY)

router = APIRouter(tags=["portfolio"], dependencies=[Depends(current_session)])

Range = Literal["1w", "1m", "3m", "1y", "all"]
RANGES: Final[dict[str, timedelta | None]] = {
    "1w": timedelta(weeks=1),
    "1m": timedelta(days=30),
    "3m": timedelta(days=91),
    "1y": timedelta(days=365),
    "all": None,
}
SHORT_RANGES: Final = {"1w", "1m"}  # every 5-minute point; longer ranges use daily closes
CENT: Final = Decimal("0.01")
RATIO: Final = Decimal("0.000001")


def _portfolio(ctx: Ctx) -> PortfolioOut:
    try:
        return queries.portfolio(ctx.snapshots.get(STATE_KEY), ctx.db, ctx.clock.now())
    except queries.EngineStateMissingError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc


@router.get("/portfolio", response_model=PortfolioOut)
def portfolio(ctx: Ctx) -> PortfolioOut:
    """Cash, equity, trading capital, exposure, P&L and positions (from the engine's state)."""
    return _portfolio(ctx)


def _m(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_EVEN)


def _r(value: Decimal) -> Decimal:
    return value.quantize(RATIO, ROUND_HALF_EVEN)


def _goal(stored: dict[str, object] | None) -> history.Goal | None:
    keys = ("starting_capital", "target_annual_return", "horizon_years")
    if not stored or any(stored.get(k) is None for k in keys):
        return None
    return history.Goal(
        starting_capital=Decimal(str(stored["starting_capital"])),
        target_annual_return=Decimal(str(stored["target_annual_return"])),
        horizon_years=Decimal(str(stored["horizon_years"])),
        monthly_contribution=Decimal(str(stored.get("monthly_contribution") or 0)),
        max_drawdown=Decimal(str(stored["max_drawdown"])),
    )


def _progress(p: history.Progress | None) -> GoalProgressOut | None:
    if p is None:
        return None
    return GoalProgressOut(
        elapsed_years=p.elapsed_years.quantize(Decimal("0.0001")),
        required_return_to_date=_r(p.required_return_to_date),
        actual_return_to_date=_r(p.actual_return_to_date),
        on_track=p.on_track,
        target_value=_m(p.target_value),
        equity=_m(p.equity),
        current_drawdown=_r(p.current_drawdown),
        max_drawdown=p.max_drawdown,
    )


@router.get("/portfolio/history", response_model=PortfolioHistoryOut)
def portfolio_history(ctx: Ctx, range: Range = "3m") -> PortfolioHistoryOut:  # noqa: A002
    """Equity vs benchmark and drawdown, returns excluding deposits (spec 011), plus goal
    progress over all history when your goals have a target."""
    now = ctx.clock.now()
    every = SqlEquityStore(ctx.db).points()
    flows = queries.external_flows(ctx.db)
    closes = queries.benchmark_closes(ctx.db, ctx.api.benchmark, now + timedelta(days=1))
    span = RANGES[range]
    shown = [p for p in every if span is None or p.at >= now - span]
    if range not in SHORT_RANGES:
        shown = history.daily_closes(shown)
    rows = history.build(shown, flows=flows, closes=closes)
    s = history.summarize(rows)
    goal = _goal(ctx.snapshots.goals())
    progress = None
    if goal is not None:
        progress = history.goal_progress(goal, history.build(every, flows=flows, closes=[]), now)
    return PortfolioHistoryOut(
        range=range,
        benchmark_symbol=ctx.api.benchmark.upper(),
        points=[
            HistoryPointOut(
                at=r.at,
                equity=_m(r.equity),
                growth=_m(r.growth),
                benchmark=None if r.benchmark is None else _m(r.benchmark),
                drawdown=_r(r.drawdown),
            )
            for r in rows
        ],
        summary=HistorySummaryOut(
            start_equity=None if s.start_equity is None else _m(s.start_equity),
            end_equity=None if s.end_equity is None else _m(s.end_equity),
            return_ex_deposits=_r(s.return_ex_deposits),
            max_drawdown=_r(s.max_drawdown),
            current_drawdown=_r(s.current_drawdown),
        ),
        goal_progress=_progress(progress),
    )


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
    """Per bot, from fills: trades, win rate, realized P&L, profit factor, max drawdown. Without
    test trades (spec 016): they say nothing about a strategy."""
    return queries.bot_analytics([f for f in queries.all_fills(ctx.db) if f.bot_id != TEST_BOT])


__all__ = ["STATE_KEY", "router"]
