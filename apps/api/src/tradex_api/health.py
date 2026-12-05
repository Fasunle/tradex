"""Liveness and readiness endpoints."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel

router = APIRouter(tags=["health"])

type Check = Callable[[], Awaitable[bool]]


@dataclass(frozen=True, slots=True)
class ReadinessChecks:
    """Named async checks. Swapped out in tests."""

    checks: dict[str, Check]


class HealthOut(BaseModel):
    status: str


class ReadyOut(BaseModel):
    status: str
    checks: dict[str, bool]


def get_checks(request: Request) -> ReadinessChecks:
    checks: ReadinessChecks = request.app.state.readiness
    return checks


@router.get("/health", response_model=HealthOut)
async def health() -> HealthOut:
    """Liveness: the process is up."""
    return HealthOut(status="ok")


@router.get("/ready", response_model=ReadyOut)
async def ready(
    response: Response, checks: Annotated[ReadinessChecks, Depends(get_checks)]
) -> ReadyOut:
    """Readiness: dependencies (DB, Redis) answer. 503 if any fails."""
    results = {name: await check() for name, check in checks.checks.items()}
    ok = all(results.values())
    if not ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadyOut(status="ok" if ok else "degraded", checks=results)
