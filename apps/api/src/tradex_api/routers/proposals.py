"""Proposals: the approval queue (read) and approve/reject (commands, spec 010).

The engine calls ``ApprovalQueue.approve/reject``: idempotent, with a fresh-price check, and
every approved order still passes the risk gate.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, Field

from tradex_api import queries
from tradex_api.auth.deps import Ctx, current_session
from tradex_api.commands import Submit
from tradex_api.routers.common import ACCEPTED, BotIdQuery, Limit
from tradex_api.schemas import CommandOut, ProposalOut
from tradex_db.commands import CommandKind

router = APIRouter(prefix="/proposals", tags=["proposals"], dependencies=[Depends(current_session)])

ProposalId = Annotated[str, Path(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.:\-]+$")]
Status = Annotated[str | None, Query(pattern=r"^[a-z_]{1,16}$")]


class RejectIn(BaseModel):
    reason: str = Field(default="", max_length=200)


@router.get("", response_model=list[ProposalOut])
def list_proposals(
    ctx: Ctx, status: Status = None, bot_id: BotIdQuery = None, limit: Limit = 100
) -> list[ProposalOut]:
    """Pending first, each with the risk decision and the research thesis behind it."""
    return queries.proposals(ctx.db, status=status, bot_id=bot_id, limit=limit)


@router.post("/{proposal_id}/approve", status_code=ACCEPTED)
def approve(proposal_id: ProposalId, submit: Submit) -> CommandOut:
    return submit(CommandKind.APPROVE_PROPOSAL, {"proposal_id": proposal_id})


@router.post("/{proposal_id}/reject", status_code=ACCEPTED)
def reject(proposal_id: ProposalId, submit: Submit, body: RejectIn | None = None) -> CommandOut:
    payload: dict[str, Any] = {"proposal_id": proposal_id}
    if body is not None and body.reason:
        payload["reason"] = body.reason
    return submit(CommandKind.REJECT_PROPOSAL, payload)


__all__ = ["router"]
