"""Test rig for the API (used by ``apps/api/tests``): in-memory SQLite, a fixed clock, a fake
event stream and a client that signs in with real password + TOTP codes."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import pyotp
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

from tradex_api.auth.crypto import SecretBox, new_fernet_key
from tradex_api.auth.service import AuthService
from tradex_api.context import ApiContext, RateLimiter
from tradex_api.events import StreamEvent, parse_id
from tradex_api.health import ReadinessChecks
from tradex_api.main import create_app
from tradex_api.routers.ws import WsConfig
from tradex_api.settings import ApiSettings
from tradex_core.clock import FixedClock
from tradex_core.settings import Environment, Settings, TradingMode
from tradex_db.audit_store import SqlAuditLog
from tradex_db.base import Base
from tradex_db.commands import SqlCommandStore
from tradex_db.snapshot_store import SqlSnapshotStore

T0 = datetime(2026, 12, 7, 15, 0, 10, tzinfo=UTC)
ORIGIN = "http://localhost:3000"
HTTP_OK = 200
USER = "me"
PASSWORD = "correct horse battery"  # noqa: S105  # nosec B105 - test-only fixture


@dataclass
class FakeEvents:
    """In-memory ``EventSource``: ids ``<n>-0``, oldest first; ``trim`` drops old entries."""

    events: list[StreamEvent] = field(default_factory=list)

    def add(self, kind: str, payload: dict[str, Any]) -> StreamEvent:
        n = (parse_id(self.events[-1].id) or (0, 0))[0] + 1 if self.events else 1
        event = StreamEvent(f"{n}-0", kind, T0.isoformat(), payload)
        self.events.append(event)
        return event

    def trim(self, keep: int) -> None:
        self.events = self.events[-keep:]

    async def first_id(self) -> str | None:
        return self.events[0].id if self.events else None

    async def last_id(self) -> str | None:
        return self.events[-1].id if self.events else None

    async def read(self, after: str, block_ms: int) -> list[StreamEvent]:
        floor = parse_id(after) or (0, 0)
        out = [e for e in self.events if (parse_id(e.id) or (0, 0)) > floor]
        if not out:
            await asyncio.sleep(block_ms / 1000)
        return out


def make_db() -> Engine:
    # TestClient runs the app in a worker thread: share the one in-memory connection across threads.
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    return engine


@dataclass
class Rig:
    db: Engine
    clock: FixedClock
    ctx: ApiContext
    events: FakeEvents
    client: TestClient
    secret: str = ""

    def code(self) -> str:
        return pyotp.TOTP(self.secret).at(self.clock.now())

    def wrong_code(self) -> str:
        """A well-formed code that is not valid in the current ±1-step window."""
        totp, now = pyotp.TOTP(self.secret), self.clock.now()
        valid = {totp.at(now + timedelta(seconds=30 * k)) for k in (-1, 0, 1)}
        return next(c for c in ("000000", "111111", "222222", "333333") if c not in valid)

    def next_code(self) -> str:
        """A code from a fresh 30 s step (a step is accepted only once)."""
        self.clock.advance(timedelta(seconds=30))
        return self.code()

    def login(self) -> None:
        r = self.client.post(
            "/auth/login", json={"username": USER, "password": PASSWORD, "code": self.next_code()}
        )
        if r.status_code != HTTP_OK:
            raise RuntimeError(f"login failed: {r.status_code} {r.text}")

    def csrf(self, **extra: str) -> dict[str, str]:
        return {"X-CSRF-Token": self.client.cookies.get("tradex_csrf") or "", **extra}

    def command_headers(self, key: str, **extra: str) -> dict[str, str]:
        return self.csrf(**{"Idempotency-Key": key, **extra})

    def stale_reauth(self) -> None:
        """Move past the 5-minute re-auth window (keeping the session alive)."""
        self.clock.advance(timedelta(minutes=6))
        if self.client.get("/auth/me").status_code != HTTP_OK:
            raise RuntimeError("session expired while moving past the re-auth window")


def build_rig(
    *,
    environment: Environment = Environment.TEST,
    mode: TradingMode = TradingMode.PAPER,
    api: ApiSettings | None = None,
    with_auth: bool = True,
    rate: int = 1_000,
) -> Rig:
    db = make_db()
    clock = FixedClock(T0)
    audit = SqlAuditLog(db)
    api = api or ApiSettings(
        _env_file=None,
        api_origin=ORIGIN,
        session_secret="s" * 32,
        totp_key=new_fernet_key(),
    )
    auth = None
    if with_auth and api.totp_key is not None:
        auth = AuthService(db, clock, SecretBox(api.totp_key.get_secret_value()), audit)
    events = FakeEvents()
    settings = Settings(
        _env_file=None,
        environment=environment,
        trading_mode=mode,
        live_trading_confirmed=mode is TradingMode.LIVE,
    )
    ctx = ApiContext(
        settings=settings,
        api=api,
        db=db,
        clock=clock,
        auth=auth,
        audit=audit,
        commands=SqlCommandStore(db),
        snapshots=SqlSnapshotStore(db),
        events=events,
        limiter=RateLimiter(rate),
    )
    app = create_app(settings, ReadinessChecks(checks={}), ctx, WsConfig(block_ms=5))
    rig = Rig(db, clock, ctx, events, TestClient(app))
    if auth is not None:
        rig.secret = pyotp.parse_uri(auth.create_user(USER, PASSWORD)).secret
    return rig
