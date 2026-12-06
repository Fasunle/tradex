"""Single-user auth state machine (spec 010, doc 08 §2.3): login, lockout, sessions, re-auth.

Everything lives in the database (``users``, ``sessions``), so lockouts and sessions survive
restarts. Every login, failure, lockout and logout is written to the hash-chained audit log.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Engine, delete, select
from sqlalchemy.orm import Session

from tradex_api.auth.crypto import (
    SecretBox,
    enrolment_uri,
    hash_password,
    new_token,
    new_totp_secret,
    token_hash,
    verify_password,
    verify_totp,
)
from tradex_api.settings import (
    LOCKOUT_DURATION,
    LOCKOUT_FAILURES,
    LOCKOUT_WINDOW,
    REAUTH_WINDOW,
    SESSION_ABSOLUTE,
    SESSION_IDLE,
)
from tradex_core.clock import Clock
from tradex_db.audit_store import SqlAuditLog
from tradex_db.models import SessionRow, UserRow

MIN_PASSWORD = 12


class LoginFailure(enum.StrEnum):
    INVALID = "invalid"  # wrong user, password or code (never says which)
    LOCKED = "locked"


class LoginError(Exception):
    def __init__(self, failure: LoginFailure) -> None:
        super().__init__(failure.value)
        self.failure = failure


@dataclass(frozen=True, slots=True)
class SessionInfo:
    token_hash: str
    user_id: int
    username: str
    created_at: datetime
    reauth_at: datetime | None

    def reauthenticated(self, now: datetime) -> bool:
        return self.reauth_at is not None and now - self.reauth_at <= REAUTH_WINDOW


class AuthService:
    def __init__(self, engine: Engine, clock: Clock, box: SecretBox, audit: SqlAuditLog) -> None:
        self._engine = engine
        self._clock = clock
        self._box = box
        self._audit = audit

    # ------------------------------------------------------------------ enrolment

    def create_user(self, username: str, password: str) -> str:
        """Create or replace the single user. Returns the TOTP enrolment URI (shown once).

        Replacing the user signs out every session.
        """
        username = username.strip()
        if not username:
            raise ValueError("username is required")
        if len(password) < MIN_PASSWORD:
            raise ValueError(f"password must be at least {MIN_PASSWORD} characters")
        secret = new_totp_secret()
        now = self._clock.now()
        with Session(self._engine) as session, session.begin():
            session.execute(delete(SessionRow))
            session.execute(delete(UserRow))
            session.add(
                UserRow(
                    username=username,
                    password_hash=hash_password(password),
                    totp_secret=self._box.seal(secret),
                    last_totp_step=None,
                    failed_logins=0,
                    created_at=now,
                )
            )
        self._audit.append("cli", "user_created", {"username": username}, now)
        return enrolment_uri(secret, username)

    # ------------------------------------------------------------------ login

    def login(self, username: str, password: str, code: str, ip: str) -> tuple[str, SessionInfo]:
        """Check password + TOTP. Returns ``(cookie token, session)``; raises ``LoginError``.

        The failure counter is committed *before* the error is raised (a rollback would undo
        the lockout), and audit rows are written after the transaction.
        """
        now = self._clock.now()
        token = new_token()
        failure: LoginFailure | None = None
        audit: list[tuple[str, str, dict[str, object]]] = []
        info: SessionInfo | None = None
        with Session(self._engine) as session, session.begin():
            user = session.scalars(select(UserRow).where(UserRow.username == username)).first()
            if user is None:
                failure = LoginFailure.INVALID
                audit.append(("anonymous", "login_failed", {"ip": ip, "reason": "user"}))
            elif user.locked_until is not None and now < user.locked_until:
                failure = LoginFailure.LOCKED
                audit.append((username, "login_locked", {"ip": ip}))
            else:
                step = None
                if verify_password(user.password_hash, password):
                    secret = self._box.open(user.totp_secret)
                    step = verify_totp(secret, code, now, user.last_totp_step)
                if step is None:
                    locked = self._record_failure(user, now)
                    failure = LoginFailure.LOCKED if locked else LoginFailure.INVALID
                    audit.append((username, "login_failed", {"ip": ip, "locked": locked}))
                    if locked:
                        audit.append((username, "account_locked", {"ip": ip}))
                else:
                    user.last_totp_step = step
                    user.failed_logins = 0
                    user.first_failure_at = None
                    user.locked_until = None
                    # A fresh login counts as a re-authentication (the code was just entered).
                    row = SessionRow(
                        token_hash=token_hash(token),
                        user_id=user.id,
                        created_at=now,
                        last_seen_at=now,
                        reauth_at=now,
                    )
                    session.add(row)
                    info = SessionInfo(row.token_hash, user.id, user.username, now, now)
                    audit.append((username, "login", {"ip": ip}))
        for actor, action, payload in audit:
            self._audit.append(actor, action, payload, now)
        if failure is not None or info is None:
            raise LoginError(failure or LoginFailure.INVALID)
        return token, info

    @staticmethod
    def _record_failure(user: UserRow, now: datetime) -> bool:
        if user.first_failure_at is None or now - user.first_failure_at > LOCKOUT_WINDOW:
            user.first_failure_at = now
            user.failed_logins = 0
        user.failed_logins += 1
        if user.failed_logins >= LOCKOUT_FAILURES:
            user.locked_until = now + LOCKOUT_DURATION
            user.failed_logins = 0
            user.first_failure_at = None
            return True
        return False

    # ------------------------------------------------------------------ sessions

    def session(self, token: str, *, touch: bool = True) -> SessionInfo | None:
        """The live session for a cookie token, or None if unknown/expired.

        ``touch`` resets the idle timer (a request from you). The WebSocket re-checks with
        ``touch=False``, so an open dashboard tab doesn't keep a session alive by itself.
        """
        now = self._clock.now()
        with Session(self._engine) as session, session.begin():
            row = session.get(SessionRow, token_hash(token))
            if row is None:
                return None
            if now - row.last_seen_at > SESSION_IDLE or now - row.created_at > SESSION_ABSOLUTE:
                session.delete(row)
                return None
            user = session.get(UserRow, row.user_id)
            if user is None:  # pragma: no cover - the FK cascades; defensive only
                return None
            if touch:
                row.last_seen_at = now
            return SessionInfo(
                row.token_hash, user.id, user.username, row.created_at, row.reauth_at
            )

    def logout(self, info: SessionInfo) -> None:
        with Session(self._engine) as session, session.begin():
            session.execute(delete(SessionRow).where(SessionRow.token_hash == info.token_hash))
        self._audit.append(info.username, "logout", {}, self._clock.now())

    def reauthenticate(self, info: SessionInfo, code: str) -> SessionInfo | None:
        """Accept a fresh TOTP code for this session. Failures count toward the lockout."""
        now = self._clock.now()
        audit: list[tuple[str, dict[str, object]]] = []
        ok = False
        with Session(self._engine) as session, session.begin():
            user = session.get(UserRow, info.user_id)
            row = session.get(SessionRow, info.token_hash)
            if user is None or row is None:
                return None
            locked = user.locked_until is not None and now < user.locked_until
            step = None
            if not locked:
                step = verify_totp(self._box.open(user.totp_secret), code, now, user.last_totp_step)
            if step is None:
                if not locked and self._record_failure(user, now):
                    audit.append(("account_locked", {"via": "reauth"}))
                audit.append(("reauth_failed", {"locked": locked}))
            else:
                user.last_totp_step = step
                row.reauth_at = now
                audit.append(("reauth", {}))
                ok = True
        for action, payload in audit:
            self._audit.append(info.username, action, payload, now)
        if not ok:
            return None
        return SessionInfo(info.token_hash, info.user_id, info.username, info.created_at, now)


__all__ = ["AuthService", "LoginError", "LoginFailure", "SessionInfo"]
