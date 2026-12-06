"""Command status: the outcome of a queued command (spec 010). The WebSocket also pushes it."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, status

from tradex_api.auth.deps import Ctx, current_session
from tradex_api.queries import command_out
from tradex_api.routers.common import Limit
from tradex_api.schemas import CommandOut

router = APIRouter(prefix="/commands", tags=["commands"], dependencies=[Depends(current_session)])


@router.get("", response_model=list[CommandOut])
def recent(ctx: Ctx, limit: Limit = 50) -> list[CommandOut]:
    now = ctx.clock.now()
    return [command_out(c, now) for c in ctx.commands.recent(limit)]


@router.get("/{command_id}", response_model=CommandOut)
def get_command(
    command_id: Annotated[str, Path(min_length=36, max_length=36)], ctx: Ctx
) -> CommandOut:
    command = ctx.commands.get(command_id)
    if command is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown command")
    return command_out(command, ctx.clock.now())


__all__ = ["router"]
