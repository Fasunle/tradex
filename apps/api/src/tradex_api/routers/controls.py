"""Controls: kill switch (halt + flatten all), re-arm, reconciliation reset (spec 010).

Halting never needs re-authentication (it only reduces risk). Re-arming and resetting a
reconciliation halt do, with a written reason.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from tradex_api.auth.deps import current_session, require_reauth
from tradex_api.commands import Submit
from tradex_api.routers.common import ACCEPTED, Reason
from tradex_api.schemas import CommandOut
from tradex_db.commands import CommandKind

DEFAULT_HALT_REASON = "kill switch from the dashboard"

router = APIRouter(prefix="/controls", tags=["controls"], dependencies=[Depends(current_session)])


class HaltIn(BaseModel):
    reason: str = Field(default=DEFAULT_HALT_REASON, min_length=1, max_length=200)


class ReasonIn(BaseModel):
    reason: Reason


@router.post("/halt", status_code=ACCEPTED)
def halt(submit: Submit, body: HaltIn | None = None) -> CommandOut:
    """Kill switch: stop all entries, cancel working orders and exit every position."""
    return submit(CommandKind.HALT, {"reason": (body or HaltIn()).reason})


@router.post("/rearm", status_code=ACCEPTED, dependencies=[Depends(require_reauth)])
def rearm(body: ReasonIn, submit: Submit) -> CommandOut:
    """Re-arm after a kill switch or halt (re-authentication + a written reason)."""
    return submit(CommandKind.REARM, {"reason": body.reason})


@router.post("/reconciliation/reset", status_code=ACCEPTED, dependencies=[Depends(require_reauth)])
def reset_reconciliation(body: ReasonIn, submit: Submit) -> CommandOut:
    """Clear a reconciliation halt after checking positions by hand."""
    return submit(CommandKind.RESET_RECONCILIATION, {"reason": body.reason})


__all__ = ["router"]
