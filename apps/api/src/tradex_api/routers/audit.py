"""Audit log: paged entries and the hash-chain check (read only, doc 08 §2.9)."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from tradex_api.auth.deps import Ctx, current_session
from tradex_api.routers.common import Before, Limit
from tradex_api.schemas import AuditEntryOut, AuditVerifyOut

router = APIRouter(prefix="/audit", tags=["audit"], dependencies=[Depends(current_session)])


@router.get("", response_model=list[AuditEntryOut])
def page(ctx: Ctx, before: Before = None, limit: Limit = 50) -> list[AuditEntryOut]:
    """Newest first; pass the last ``id`` as ``before`` for the next page."""
    return [
        AuditEntryOut(
            id=e.id,
            occurred_at=e.occurred_at,
            actor=e.actor,
            action=e.action,
            payload=e.payload,
            hash=e.hash,
        )
        for e in ctx.audit.page(before=before, limit=limit)
    ]


@router.get("/verify", response_model=AuditVerifyOut)
def verify(ctx: Ctx) -> AuditVerifyOut:
    """Recompute the hash chain: ``broken_at`` is the first tampered entry, if any."""
    check = ctx.audit.verify()
    return AuditVerifyOut(entries=check.entries, ok=check.ok, broken_at=check.broken_at)


__all__ = ["router"]
