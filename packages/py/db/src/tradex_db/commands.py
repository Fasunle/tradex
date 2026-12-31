"""Engine commands (spec 010): the only way the API can change what the engine does.

The API inserts a command; the engine claims queued commands, runs them through the risk gate,
OMS and capital book, and records the result. Each ``idempotency_key`` runs at most once.
Commands the engine hasn't picked up within ``max_age`` expire (never a stale approval).
"""

from __future__ import annotations

import enum
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import CursorResult, Engine, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tradex_db.models import EngineCommandRow

MAX_AGE = timedelta(minutes=5)


class CommandKind(enum.StrEnum):
    APPROVE_PROPOSAL = "approve_proposal"
    REJECT_PROPOSAL = "reject_proposal"
    CREATE_BOT = "create_bot"
    UPDATE_BOT_PARAMS = "update_bot_params"
    SET_AUTONOMY = "set_autonomy"
    SET_ALLOCATION = "set_allocation"
    SET_LOSS_LIMITS = "set_loss_limits"
    PAUSE_BOT = "pause_bot"
    RESUME_BOT = "resume_bot"
    FLATTEN_BOT = "flatten_bot"
    RUN_BOT = "run_bot"
    TEST_TRADE = "test_trade"
    DELETE_BOT = "delete_bot"
    HALT = "halt"
    REARM = "rearm"
    RESET_RECONCILIATION = "reset_reconciliation"
    MOVE_TO_TRADING = "move_to_trading"
    LOCK_TO_VAULT = "lock_to_vault"
    SIMULATED_TRANSFER = "simulated_transfer"


# Always need a re-authenticated user. SET_AUTONOMY, SET_ALLOCATION, SET_LOSS_LIMITS and CREATE_BOT
# need it only when they raise risk; the engine checks that against the current value (doc 08 §2.3).
ALWAYS_SENSITIVE = frozenset(
    {CommandKind.REARM, CommandKind.RESET_RECONCILIATION, CommandKind.MOVE_TO_TRADING}
)


class CommandStatus(enum.StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    EXPIRED = "expired"


@dataclass(frozen=True, slots=True)
class Command:
    id: str
    idempotency_key: str
    kind: CommandKind
    payload: dict[str, Any]
    actor: str
    reauthenticated: bool
    status: CommandStatus
    result: dict[str, Any] | None
    created_at: datetime
    finished_at: datetime | None


def _command(row: EngineCommandRow) -> Command:
    return Command(
        row.id,
        row.idempotency_key,
        CommandKind(row.kind),
        dict(row.payload),
        row.actor,
        row.reauthenticated,
        CommandStatus(row.status),
        None if row.result is None else dict(row.result),
        row.created_at,
        row.finished_at,
    )


class SqlCommandStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def enqueue(
        self,
        *,
        kind: CommandKind,
        payload: dict[str, Any],
        actor: str,
        reauthenticated: bool,
        idempotency_key: str,
        at: datetime,
    ) -> tuple[Command, bool]:
        """Queue a command. Returns ``(command, created)``; a replayed key returns the first."""
        row = EngineCommandRow(
            id=str(uuid.uuid4()),
            idempotency_key=idempotency_key,
            kind=kind.value,
            payload=payload,
            actor=actor,
            reauthenticated=reauthenticated,
            status=CommandStatus.QUEUED.value,
            result=None,
            created_at=at,
            finished_at=None,
        )
        try:
            with Session(self._engine) as session, session.begin():
                session.add(row)
                session.flush()
                return _command(row), True
        except IntegrityError:
            pass
        with Session(self._engine) as session:  # a replay: the first command with this key
            first = session.scalars(
                select(EngineCommandRow).where(EngineCommandRow.idempotency_key == idempotency_key)
            ).one()
            return _command(first), False

    def by_key(self, idempotency_key: str) -> Command | None:
        with Session(self._engine) as session:
            row = session.scalars(
                select(EngineCommandRow).where(EngineCommandRow.idempotency_key == idempotency_key)
            ).first()
            return None if row is None else _command(row)

    def get(self, command_id: str) -> Command | None:
        with Session(self._engine) as session:
            row = session.get(EngineCommandRow, command_id)
            return None if row is None else _command(row)

    def recent(self, limit: int = 50) -> list[Command]:
        query = select(EngineCommandRow).order_by(EngineCommandRow.created_at.desc()).limit(limit)
        with Session(self._engine) as session:
            return [_command(r) for r in session.scalars(query)]

    def claim(self, now: datetime, max_age: timedelta = MAX_AGE) -> list[Command]:
        """Queued commands in arrival order, marked running. Too-old ones expire instead."""
        claimed: list[Command] = []
        with Session(self._engine) as session, session.begin():
            rows = session.scalars(
                select(EngineCommandRow)
                .where(EngineCommandRow.status == CommandStatus.QUEUED.value)
                .order_by(EngineCommandRow.created_at, EngineCommandRow.id)
            ).all()
            for row in rows:
                expired = now - row.created_at > max_age
                status = CommandStatus.EXPIRED if expired else CommandStatus.RUNNING
                # Guarded update: only a still-queued row moves, so a command runs at most once.
                moved: CursorResult[Any] = session.execute(  # type: ignore[assignment]
                    update(EngineCommandRow)
                    .where(
                        EngineCommandRow.id == row.id,
                        EngineCommandRow.status == CommandStatus.QUEUED.value,
                    )
                    .values(
                        status=status.value,
                        finished_at=now if expired else None,
                        result={"error": "expired before the engine picked it up"}
                        if expired
                        else None,
                    )
                    .execution_options(synchronize_session=False)
                )
                if moved.rowcount and not expired:
                    session.refresh(row)
                    claimed.append(_command(row))
        return claimed

    def finish(
        self, command_id: str, status: CommandStatus, result: dict[str, Any], at: datetime
    ) -> None:
        with Session(self._engine) as session, session.begin():
            session.execute(
                update(EngineCommandRow)
                .where(
                    EngineCommandRow.id == command_id,
                    EngineCommandRow.status == CommandStatus.RUNNING.value,
                )
                .values(status=status.value, result=result, finished_at=at)
            )
