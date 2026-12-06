"""Goals: your risk level and the drawdown you can stomach (doc 04, spec 010).

Tightening is free; loosening (a higher risk level or a bigger drawdown) needs
re-authentication. Values are capped here and again by the engine, which turns goals into a
profile with ``profile_from_goals`` (kill switch <= hard cap). The engine reads goals at
start-up, so a change applies on its next restart.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Final, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from tradex_api.auth.deps import Ctx, Reauth, WriteSession, current_session

RiskLevel = Literal["conservative", "moderate", "aggressive"]
RANK: Final = {"conservative": 0, "moderate": 1, "aggressive": 2}
# The kill switch fires at 80% of your max drawdown, and never above the 30% hard cap
# (tradex_risk.limits): above 37.5% a bigger tolerance changes nothing, so it is the cap here.
MAX_DRAWDOWN_CAP: Final = Decimal("0.375")
# What the engine runs without stored goals: moderate (15% kill switch = 80% of 18.75%).
DEFAULTS: Final = {"risk_level": "moderate", "max_drawdown": "0.1875", "goal": ""}

router = APIRouter(prefix="/goals", tags=["goals"], dependencies=[Depends(current_session)])


class GoalsIn(BaseModel):
    risk_level: RiskLevel
    max_drawdown: Decimal = Field(gt=Decimal("0.01"), le=MAX_DRAWDOWN_CAP, decimal_places=4)
    goal: str = Field(default="", max_length=500)


class GoalsOut(GoalsIn):
    stored: bool
    updated_at: datetime | None = None
    applies_on_engine_restart: bool = True


def _current(ctx: Ctx) -> GoalsIn:
    stored = ctx.snapshots.goals()
    return GoalsIn.model_validate(stored or DEFAULTS)


def loosens(old: GoalsIn, new: GoalsIn) -> bool:
    return RANK[new.risk_level] > RANK[old.risk_level] or new.max_drawdown > old.max_drawdown


@router.get("", response_model=GoalsOut)
def get_goals(ctx: Ctx) -> GoalsOut:
    return GoalsOut(**_current(ctx).model_dump(), stored=ctx.snapshots.goals() is not None)


@router.put("", response_model=GoalsOut)
def put_goals(body: GoalsIn, ctx: Ctx, info: WriteSession, fresh: Reauth) -> GoalsOut:
    old = _current(ctx)
    if loosens(old, body) and not fresh:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "loosening risk needs re-authentication")
    now = ctx.clock.now()
    payload = body.model_dump(mode="json")
    ctx.snapshots.put_goals(payload, now)
    ctx.audit.append(
        info.username,
        "goals_updated",
        {"from": old.model_dump(mode="json"), "to": payload, "reauthenticated": fresh},
        now,
    )
    return GoalsOut(**body.model_dump(), stored=True, updated_at=now)


__all__ = ["router"]
