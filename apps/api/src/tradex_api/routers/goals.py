"""Goals: your risk level, the drawdown you can stomach and your target (doc 04, spec 010/011).

Tightening is free; loosening (a higher risk level or a bigger drawdown) needs
re-authentication. Values are capped here and again by the engine, which turns goals into a
profile with ``profile_from_goals`` (kill switch <= hard cap). The engine reads goals at
start-up, so a change applies on its next restart.

The target fields (starting capital, contribution, target return, horizon) drive the
feasibility check and goal progress; the engine doesn't trade on them. A goal the feasibility
check calls unrealistic is saved only once you acknowledge it, and the estimate goes in the
audit row.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Final, Literal, Self

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, model_validator

from tradex_api import feasibility
from tradex_api.auth.deps import (
    REAUTH_REQUIRED,
    Ctx,
    Reauth,
    WriteSession,
    current_session,
    rate_limit,
)
from tradex_api.feasibility import MAX_HORIZON_YEARS, NoHistoryError
from tradex_risk.limits import RiskLevel as Level
from tradex_risk.limits import profile_from_goals

RiskLevel = Literal["conservative", "moderate", "aggressive"]
RANK: Final = {"conservative": 0, "moderate": 1, "aggressive": 2}
# The kill switch fires at 80% of your max drawdown, and never above the 30% hard cap
# (tradex_risk.limits): above 37.5% a bigger tolerance changes nothing, so it is the cap here.
MAX_DRAWDOWN_CAP: Final = Decimal("0.375")
# What the engine runs without stored goals: moderate (15% kill switch = 80% of 18.75%).
DEFAULTS: Final = {"risk_level": "moderate", "max_drawdown": "0.1875", "goal": ""}
MAX_TARGET: Final = Decimal(2)  # 200%/yr: the check will say what it thinks of that
MAX_CAPITAL: Final = Decimal(1_000_000_000)

router = APIRouter(prefix="/goals", tags=["goals"], dependencies=[Depends(current_session)])

# One definition of each bound, shared by the stored goals and the feasibility check.
Drawdown = Annotated[Decimal, Field(gt=Decimal("0.01"), le=MAX_DRAWDOWN_CAP, decimal_places=4)]
TargetReturn = Annotated[Decimal, Field(ge=0, le=MAX_TARGET, decimal_places=4)]
HorizonYears = Annotated[Decimal, Field(gt=0, le=MAX_HORIZON_YEARS, decimal_places=1)]
Contribution = Annotated[Decimal, Field(ge=0, le=MAX_CAPITAL, decimal_places=2)]
Capital = Annotated[Decimal, Field(gt=0, le=MAX_CAPITAL, decimal_places=2)]


class GoalsIn(BaseModel):
    risk_level: RiskLevel
    max_drawdown: Drawdown
    goal: str = Field(default="", max_length=500)
    starting_capital: Capital | None = None
    monthly_contribution: Contribution | None = None
    target_annual_return: TargetReturn | None = None
    horizon_years: HorizonYears | None = None

    @model_validator(mode="after")
    def _target_and_horizon_together(self) -> Self:
        if (self.target_annual_return is None) != (self.horizon_years is None):
            raise ValueError("target_annual_return and horizon_years come together")
        return self


class GoalsPut(GoalsIn):
    acknowledge_unrealistic: bool = False


class GoalsOut(GoalsIn):
    stored: bool
    updated_at: datetime | None = None
    applies_on_engine_restart: bool = True


class FeasibilityIn(BaseModel):
    target_annual_return: TargetReturn
    horizon_years: HorizonYears
    max_drawdown: Drawdown


class SourceOut(BaseModel):
    kind: Literal["strategy_returns", "benchmark_proxy"]
    label: str
    start: str
    end: str


class FeasibilityOut(BaseModel):
    probability_of_target: float
    median_annual_return: float
    median_max_drawdown: float
    p95_max_drawdown: float
    probability_drawdown_breach: float
    realistic: bool
    suggestions: list[str]
    summary: str
    source: SourceOut


class LimitsOut(BaseModel):
    """What a risk level runs with at your drawdown tolerance (tradex_risk.limits)."""

    risk_level: RiskLevel
    risk_per_trade: Decimal
    max_position: Decimal
    max_crypto: Decimal
    max_open_positions: int
    daily_loss: Decimal
    weekly_loss: Decimal
    cut_drawdown: Decimal
    kill_drawdown: Decimal


def _current(ctx: Ctx) -> GoalsIn:
    stored = ctx.snapshots.goals()
    return GoalsIn.model_validate(stored or DEFAULTS)


def loosens(old: GoalsIn, new: GoalsIn) -> bool:
    return RANK[new.risk_level] > RANK[old.risk_level] or new.max_drawdown > old.max_drawdown


def _feasibility(ctx: Ctx, target: Decimal, horizon: Decimal, drawdown: Decimal) -> FeasibilityOut:
    report, src = feasibility.estimate(ctx, target, horizon, drawdown)
    r = report.result
    return FeasibilityOut(
        probability_of_target=r.probability_of_target,
        median_annual_return=r.median_annual_return,
        median_max_drawdown=r.median_max_drawdown,
        p95_max_drawdown=r.p95_max_drawdown,
        probability_drawdown_breach=r.probability_drawdown_breach,
        realistic=report.realistic,
        suggestions=list(report.suggestions),
        summary=report.summary(),
        source=SourceOut(kind=src.kind, label=src.label, start=src.start, end=src.end),
    )


@router.get("", response_model=GoalsOut)
def get_goals(ctx: Ctx) -> GoalsOut:
    return GoalsOut(**_current(ctx).model_dump(), stored=ctx.snapshots.goals() is not None)


@router.get("/limits", response_model=list[LimitsOut])
def limits(
    max_drawdown: Annotated[Decimal, Query(gt=Decimal("0.01"), le=MAX_DRAWDOWN_CAP)],
) -> list[LimitsOut]:
    """Each risk level's limits for this drawdown tolerance, exactly as the engine builds them."""
    out = []
    for level in Level:
        p = profile_from_goals(level, max_drawdown)
        out.append(
            LimitsOut(
                risk_level=level.value,
                risk_per_trade=p.risk_per_trade,
                max_position=p.max_position,
                max_crypto=p.max_crypto,
                max_open_positions=p.max_open_positions,
                daily_loss=p.daily_loss,
                weekly_loss=p.weekly_loss,
                cut_drawdown=p.cut_drawdown,
                kill_drawdown=p.kill_drawdown,
            )
        )
    return out


@router.post("/feasibility", response_model=FeasibilityOut, dependencies=[Depends(rate_limit)])
def check_feasibility(body: FeasibilityIn, ctx: Ctx) -> FeasibilityOut:
    """Monte Carlo estimate for a goal. Changes nothing (no CSRF token needed)."""
    try:
        return _feasibility(ctx, body.target_annual_return, body.horizon_years, body.max_drawdown)
    except NoHistoryError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


def _estimate_for(ctx: Ctx, body: GoalsIn) -> FeasibilityOut | None:
    if body.target_annual_return is None or body.horizon_years is None:
        return None
    try:
        return _feasibility(ctx, body.target_annual_return, body.horizon_years, body.max_drawdown)
    except NoHistoryError:
        return None


def _audit_view(est: FeasibilityOut | None) -> dict[str, Any] | None:
    if est is None:
        return None
    return {
        "source": est.source.kind,
        "realistic": est.realistic,
        "probability_of_target": est.probability_of_target,
        "p95_max_drawdown": est.p95_max_drawdown,
    }


@router.put("", response_model=GoalsOut)
def put_goals(body: GoalsPut, ctx: Ctx, info: WriteSession, fresh: Reauth) -> GoalsOut:
    old = _current(ctx)
    if loosens(old, body) and not fresh:
        raise HTTPException(status.HTTP_403_FORBIDDEN, REAUTH_REQUIRED)  # loosening risk
    est = _estimate_for(ctx, body)
    if est is not None and not est.realistic and not body.acknowledge_unrealistic:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"this goal looks unrealistic ({est.summary}) - acknowledge it to save anyway",
        )
    now = ctx.clock.now()
    goals = GoalsIn.model_validate(body.model_dump(exclude={"acknowledge_unrealistic"}))
    payload = goals.model_dump(mode="json", exclude_none=True)
    ctx.snapshots.put_goals(payload, now)
    ctx.audit.append(
        info.username,
        "goals_updated",
        {
            "from": old.model_dump(mode="json", exclude_none=True),
            "to": payload,
            "reauthenticated": fresh,
            "feasibility": _audit_view(est),
            "acknowledged_unrealistic": body.acknowledge_unrealistic,
        },
        now,
    )
    return GoalsOut(**goals.model_dump(), stored=True, updated_at=now)


__all__ = ["router"]
