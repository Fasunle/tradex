"""``SqlAuditLog``: the hash-chained audit trail (doc 08 §2.9) in the database.

Both the API and the engine append. ``prev_hash`` is unique, so two writers can't fork the
chain: the one that loses the race gets an integrity error and retries on the new tail.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Engine, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tradex_core.audit import GENESIS_HASH, ChainedEntry, canonical_json, compute_hash, verify_chain
from tradex_db.models import AuditLog

RETRIES = 5


class AuditWriteError(RuntimeError):
    """The chain tail kept moving (heavy contention); the action must not be treated as done."""


@dataclass(frozen=True, slots=True)
class AuditEntry:
    id: int
    occurred_at: datetime
    actor: str
    action: str
    payload: dict[str, Any]
    hash: str


@dataclass(frozen=True, slots=True)
class ChainCheck:
    entries: int
    broken_at: int | None  # audit row id of the first broken entry

    @property
    def ok(self) -> bool:
        return self.broken_at is None


def _hashed(at: datetime, actor: str, action: str, payload: Mapping[str, Any]) -> dict[str, Any]:
    return {"at": at.isoformat(), "actor": actor, "action": action, "payload": payload}


class SqlAuditLog:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def append(
        self, actor: str, action: str, payload: Mapping[str, Any], at: datetime
    ) -> AuditEntry:
        # Round-trip through canonical JSON: Decimals/datetimes become strings, so what is
        # stored is exactly what was hashed.
        clean: dict[str, Any] = json.loads(canonical_json(payload))
        for _ in range(RETRIES):
            try:
                with Session(self._engine) as session, session.begin():
                    tail = session.scalars(
                        select(AuditLog.hash).order_by(AuditLog.id.desc()).limit(1)
                    ).first()
                    prev = tail or GENESIS_HASH
                    row = AuditLog(
                        occurred_at=at,
                        actor=actor,
                        action=action,
                        payload=clean,
                        prev_hash=prev,
                        hash=compute_hash(prev, _hashed(at, actor, action, clean)),
                    )
                    session.add(row)
                    session.flush()
                    return AuditEntry(row.id, at, actor, action, clean, row.hash)
            except IntegrityError:
                continue
        raise AuditWriteError("audit chain tail kept changing; retry the action")

    def page(self, *, before: int | None = None, limit: int = 50) -> list[AuditEntry]:
        query = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
        if before is not None:
            query = query.where(AuditLog.id < before)
        with Session(self._engine) as session:
            return [
                AuditEntry(r.id, r.occurred_at, r.actor, r.action, dict(r.payload), r.hash)
                for r in session.scalars(query)
            ]

    def count(self) -> int:
        with Session(self._engine) as session:
            return int(session.scalar(select(func.count()).select_from(AuditLog)) or 0)

    def verify(self) -> ChainCheck:
        with Session(self._engine) as session:
            rows = session.scalars(select(AuditLog).order_by(AuditLog.id)).all()
            entries = [
                ChainedEntry(
                    _hashed(r.occurred_at, r.actor, r.action, dict(r.payload)), r.prev_hash, r.hash
                )
                for r in rows
            ]
            broken = verify_chain(entries)
            return ChainCheck(len(rows), None if broken is None else rows[broken].id)
