"""Queueing engine commands from the API (spec 010). The API never trades: it validates, audits
and inserts a row; the engine runs it through the risk gate, OMS and capital book.

Every command needs an ``Idempotency-Key``: a replay returns the first command (a replay with
a different kind is refused). Commands that always raise risk are refused here without a
re-authenticated session; the bots router does the same for conditional raises (autonomy or an
allocation above the stored value). The engine re-checks everything against current values.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, Header, HTTPException, Response, status

from tradex_api.auth.deps import REAUTH_REQUIRED, Ctx, Reauth, WriteSession
from tradex_api.auth.service import SessionInfo
from tradex_api.context import ApiContext
from tradex_api.queries import command_out
from tradex_api.schemas import CommandOut
from tradex_db.commands import ALWAYS_SENSITIVE, CommandKind

IDEMPOTENCY_HEADER = "Idempotency-Key"

IdempotencyKey = Annotated[
    str,
    Header(
        alias=IDEMPOTENCY_HEADER,
        min_length=8,
        max_length=64,
        pattern=r"^[A-Za-z0-9_.:\-]+$",
        description="Unique per command (e.g. a UUID); a replay returns the first command.",
    ),
]


def submit(
    ctx: ApiContext,
    info: SessionInfo,
    kind: CommandKind,
    payload: dict[str, Any],
    *,
    key: str,
    reauthenticated: bool,
    response: Response,
) -> CommandOut:
    if kind in ALWAYS_SENSITIVE and not reauthenticated:
        raise HTTPException(status.HTTP_403_FORBIDDEN, REAUTH_REQUIRED)
    now = ctx.clock.now()
    command, created = ctx.commands.enqueue(
        kind=kind,
        payload=payload,
        actor=info.username,
        reauthenticated=reauthenticated,
        idempotency_key=key,
        at=now,
    )
    if not created and command.kind is not kind:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Idempotency-Key was used for another command"
        )
    if created:
        ctx.audit.append(
            info.username,
            "command_queued",
            {
                "command_id": command.id,
                "kind": kind.value,
                "payload": payload,
                "reauthenticated": reauthenticated,
            },
            now,
        )
    response.status_code = status.HTTP_202_ACCEPTED
    return command_out(command, now, replayed=not created)


@dataclass(frozen=True, slots=True)
class Submitter:
    """One command request: session (with CSRF checked), re-auth flag and idempotency key."""

    ctx: ApiContext
    info: SessionInfo
    reauthenticated: bool
    key: str
    response: Response

    def __call__(self, kind: CommandKind, payload: dict[str, Any]) -> CommandOut:
        return submit(
            self.ctx,
            self.info,
            kind,
            payload,
            key=self.key,
            reauthenticated=self.reauthenticated,
            response=self.response,
        )


def submitter(
    ctx: Ctx, info: WriteSession, fresh: Reauth, key: IdempotencyKey, response: Response
) -> Submitter:
    return Submitter(ctx, info, fresh, key, response)


Submit = Annotated[Submitter, Depends(submitter)]

__all__ = ["IDEMPOTENCY_HEADER", "IdempotencyKey", "Submit", "Submitter", "submit"]
