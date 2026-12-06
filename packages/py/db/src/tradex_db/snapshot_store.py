"""Engine snapshots and goals (spec 010): small JSON documents shared by the engine (writer)
and the API (reader), so the API never needs broker access."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from tradex_core.audit import canonical_json
from tradex_db.models import EngineSnapshotRow, GoalsRow

GOALS_ID = 1


@dataclass(frozen=True, slots=True)
class Snapshot:
    key: str
    payload: dict[str, Any]
    updated_at: datetime


def _json(payload: dict[str, Any]) -> dict[str, Any]:
    """Decimals and datetimes as strings (JSON columns can't hold them)."""
    out: dict[str, Any] = json.loads(canonical_json(payload))
    return out


class SqlSnapshotStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def put(self, key: str, payload: dict[str, Any], at: datetime) -> None:
        with Session(self._engine) as session, session.begin():
            session.merge(EngineSnapshotRow(key=key, payload=_json(payload), updated_at=at))

    def get(self, key: str) -> Snapshot | None:
        with Session(self._engine) as session:
            row = session.get(EngineSnapshotRow, key)
            return None if row is None else Snapshot(row.key, dict(row.payload), row.updated_at)

    def put_goals(self, payload: dict[str, Any], at: datetime) -> None:
        with Session(self._engine) as session, session.begin():
            session.merge(GoalsRow(id=GOALS_ID, payload=_json(payload), updated_at=at))

    def goals(self) -> dict[str, Any] | None:
        with Session(self._engine) as session:
            row = session.get(GoalsRow, GOALS_ID)
            return None if row is None else dict(row.payload)
