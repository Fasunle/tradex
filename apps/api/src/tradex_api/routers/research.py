"""Research: reports and the scorecard (read only, spec 010).

The scorecard is computed by the engine (nightly and on ``pnpm scorecard``) and stored as a
snapshot: the API process never imports the research (LLM) side.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from tradex_api import queries
from tradex_api.auth.deps import Ctx, current_session
from tradex_api.routers.common import Limit
from tradex_api.schemas import ReportDetailOut, ReportOut, ScorecardOut

SCORECARD_KEY = "scorecard"  # tradex_engine.research_pipeline_job.SCORECARD_KEY

router = APIRouter(prefix="/research", tags=["research"], dependencies=[Depends(current_session)])

Symbol = Annotated[str | None, Query(pattern=r"^[A-Z0-9./\-]{1,32}$")]


@router.get("/reports", response_model=list[ReportOut])
def list_reports(ctx: Ctx, symbol: Symbol = None, limit: Limit = 50) -> list[ReportOut]:
    return queries.reports(ctx.db, symbol=symbol, limit=limit)


@router.get("/reports/{report_id}", response_model=ReportDetailOut)
def get_report(report_id: uuid.UUID, ctx: Ctx) -> ReportDetailOut:
    """The full report, with its cited sources."""
    found = queries.report(ctx.db, report_id)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown report")
    return found


@router.get("/scorecard", response_model=ScorecardOut)
def scorecard(ctx: Ctx) -> ScorecardOut:
    """Hit rate and excess return of past reports by verdict and conviction."""
    snap = ctx.snapshots.get(SCORECARD_KEY)
    if snap is None:
        return ScorecardOut(as_of=None, reports=0, benchmark=None, horizons=[], rows=[])
    p = snap.payload
    return ScorecardOut(
        as_of=snap.updated_at,
        reports=int(p.get("reports", 0)),
        benchmark=p.get("benchmark"),
        horizons=list(p.get("horizons", [])),
        rows=list(p.get("rows", [])),
    )


__all__ = ["router"]
