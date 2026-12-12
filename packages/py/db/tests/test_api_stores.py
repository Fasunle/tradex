"""Command, audit and snapshot stores (spec 010) on in-memory SQLite."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import create_engine, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from tradex_db.audit_store import AuditWriteError, SqlAuditLog
from tradex_db.base import Base
from tradex_db.commands import CommandKind, CommandStatus, SqlCommandStore
from tradex_db.models import AuditLog
from tradex_db.snapshot_store import SqlSnapshotStore

T0 = datetime(2026, 12, 7, 15, tzinfo=UTC)


def make_db() -> Engine:
    engine = create_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return engine


@pytest.fixture
def db() -> Engine:
    return make_db()


def enqueue(store: SqlCommandStore, key: str, at: datetime = T0) -> tuple[object, bool]:
    return store.enqueue(
        kind=CommandKind.PAUSE_BOT,
        payload={"bot_id": "b1"},
        actor="me",
        reauthenticated=False,
        idempotency_key=key,
        at=at,
    )


def test_commands_are_idempotent_by_key(db: Engine) -> None:
    store = SqlCommandStore(db)
    first, created = store.enqueue(
        kind=CommandKind.HALT,
        payload={"reason": "x"},
        actor="me",
        reauthenticated=False,
        idempotency_key="k1",
        at=T0,
    )
    again, created_again = store.enqueue(
        kind=CommandKind.HALT,
        payload={"reason": "other"},
        actor="me",
        reauthenticated=False,
        idempotency_key="k1",
        at=T0,
    )
    assert created
    assert not created_again
    assert again == first
    assert store.get(first.id) == first
    assert store.by_key("k1") == first
    assert store.get("nope") is None
    assert store.by_key("nope") is None


def test_claim_runs_in_order_and_expires_old_commands(db: Engine) -> None:
    store = SqlCommandStore(db)
    enqueue(store, "old", T0 - timedelta(minutes=10))
    enqueue(store, "a", T0)
    enqueue(store, "b", T0 + timedelta(seconds=1))
    claimed = store.claim(T0 + timedelta(seconds=2))
    assert [c.idempotency_key for c in claimed] == ["a", "b"]
    assert all(c.status is CommandStatus.RUNNING for c in claimed)
    old = store.by_key("old")
    assert old is not None
    assert old.status is CommandStatus.EXPIRED
    assert store.claim(T0 + timedelta(seconds=3)) == []  # nothing runs twice
    store.finish(claimed[0].id, CommandStatus.DONE, {"ok": True}, T0)
    store.finish(claimed[0].id, CommandStatus.FAILED, {"late": True}, T0)  # already finished
    done = store.get(claimed[0].id)
    assert done is not None
    assert (done.status, done.result) == (CommandStatus.DONE, {"ok": True})
    assert [c.idempotency_key for c in store.recent()][:1] == ["b"]


@settings(max_examples=40, deadline=None)
@given(st.lists(st.sampled_from(["k1", "k2", "k3"]), max_size=12), st.integers(1, 4))
def test_each_key_runs_at_most_once(keys: list[str], claims: int) -> None:
    store = SqlCommandStore(make_db())
    ran: list[str] = []
    for i, key in enumerate(keys):
        enqueue(store, key, T0 + timedelta(seconds=i))
        if i % claims == 0:
            ran += [c.idempotency_key for c in store.claim(T0 + timedelta(seconds=i))]
    ran += [c.idempotency_key for c in store.claim(T0 + timedelta(seconds=len(keys)))]
    assert sorted(ran) == sorted(set(keys))


def test_audit_chain_appends_and_verifies(db: Engine) -> None:
    log = SqlAuditLog(db)
    assert log.verify().ok
    first = log.append("me", "login", {"ip": "1.2.3.4"}, T0)
    second = log.append("engine", "command_done", {"amount": Decimal("1.50")}, T0)
    assert second.payload == {"amount": "1.50"}
    assert first.hash != second.hash
    check = log.verify()
    assert (check.ok, check.entries) == (True, 2)
    assert [e.action for e in log.page()] == ["command_done", "login"]
    assert [e.action for e in log.page(before=second.id)] == ["login"]
    assert log.count() == 2
    with Session(db) as s, s.begin():  # tamper with history
        s.execute(update(AuditLog).where(AuditLog.id == first.id).values(actor="evil"))
    assert log.verify().broken_at == first.id


def test_audit_append_retries_and_gives_up(db: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    log = SqlAuditLog(db)
    log.append("me", "a", {}, T0)
    tail = log.page()[0].hash
    calls = {"n": 0}
    real = Session.flush

    def racing_flush(self: Session, *a: object, **kw: object) -> None:
        calls["n"] += 1
        if calls["n"] == 1:  # another writer took the tail first
            with Session(db) as other, other.begin():
                other.add(
                    AuditLog(
                        occurred_at=T0,
                        actor="x",
                        action="y",
                        payload={},
                        prev_hash=tail,
                        hash="f" * 64,
                    )
                )
        real(self, *a, **kw)  # type: ignore[arg-type]

    monkeypatch.setattr(Session, "flush", racing_flush)
    entry = log.append("me", "b", {}, T0)
    assert entry.action == "b"
    assert calls["n"] == 3  # ours (lost the race), the other writer's, ours again

    def always_conflict(self: Session, *a: object, **kw: object) -> None:
        raise IntegrityError("x", {}, Exception("dup"))

    monkeypatch.setattr(Session, "flush", always_conflict)
    with pytest.raises(AuditWriteError):
        log.append("me", "c", {}, T0)


def test_snapshots_and_goals(db: Engine) -> None:
    store = SqlSnapshotStore(db)
    assert store.get("portfolio") is None
    assert store.goals() is None
    store.put("portfolio", {"cash": Decimal("10.5"), "at": T0}, T0)
    store.put("portfolio", {"cash": Decimal("11")}, T0 + timedelta(minutes=1))
    snap = store.get("portfolio")
    assert snap is not None
    assert snap.payload == {"cash": "11"}
    assert snap.updated_at == T0 + timedelta(minutes=1)
    store.put_goals({"risk_level": "moderate", "max_drawdown": Decimal("0.15")}, T0)
    assert store.goals() == {"risk_level": "moderate", "max_drawdown": "0.15"}


def test_snapshots_by_prefix_in_key_order(db: Engine) -> None:
    store = SqlSnapshotStore(db)
    store.put("walkforward:b", {"n": 2}, T0)
    store.put("walkforward:a", {"n": 1}, T0)
    store.put("walkforward_x", {"n": 3}, T0)  # '_' is not a LIKE wildcard here
    store.put("state", {"n": 0}, T0)
    assert [s.key for s in store.with_prefix("walkforward:")] == ["walkforward:a", "walkforward:b"]
    assert store.with_prefix("nope:") == []
