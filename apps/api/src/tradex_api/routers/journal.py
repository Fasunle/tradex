"""Trade journal (spec 019): every trade and missed buy with its reason. Read only."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from tradex_api import trade_journal
from tradex_api.auth.deps import Ctx, current_session
from tradex_api.routers.common import BotIdQuery, Limit
from tradex_api.schemas import JournalOut

router = APIRouter(prefix="/journal", tags=["journal"], dependencies=[Depends(current_session)])


@router.get("", response_model=JournalOut)
def journal(
    ctx: Ctx,
    bot: BotIdQuery = None,
    result: Annotated[trade_journal.Result | None, Query()] = None,
    limit: Limit = 100,
) -> JournalOut:
    """Closed trades and buys that never happened, newest first, with why and in what market."""
    return trade_journal.build(ctx.db, bot=bot, result=result, limit=limit)


@router.get("/export.csv", response_class=Response)
def export(ctx: Ctx) -> Response:
    """Every trade and missed buy with its market conditions and result, for training."""
    name = f"tradex-journal-{ctx.clock.now().date().isoformat()}.csv"
    return Response(
        trade_journal.training_csv(ctx.db),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


__all__ = ["router"]
