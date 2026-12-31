"""Everything a request handler needs, built once per app and stored on ``app.state``."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from fastapi import Request
from sqlalchemy import Engine

from tradex_api.auth.service import AuthService
from tradex_api.events import EventSource
from tradex_api.settings import ApiSettings
from tradex_core.clock import Clock
from tradex_core.settings import Settings
from tradex_db.audit_store import SqlAuditLog
from tradex_db.commands import SqlCommandStore
from tradex_db.snapshot_store import SqlSnapshotStore

if TYPE_CHECKING:  # market.py uses RateLimiter from here
    from tradex_api.market import PublicCryptoData


@dataclass
class RateLimiter:
    """Sliding one-minute window per key (client IP). In memory: the API is one process."""

    per_minute: int
    _hits: dict[str, deque[datetime]] = field(default_factory=dict)

    def allow(self, key: str, now: datetime) -> bool:
        hits = self._hits.setdefault(key, deque())
        while hits and now - hits[0] >= timedelta(minutes=1):
            hits.popleft()
        if len(hits) >= self.per_minute:
            return False
        hits.append(now)
        return True


@dataclass
class ApiContext:
    settings: Settings
    api: ApiSettings
    db: Engine
    clock: Clock
    auth: AuthService | None  # None when TRADEX_TOTP_KEY is missing: every login fails closed
    audit: SqlAuditLog
    commands: SqlCommandStore
    snapshots: SqlSnapshotStore
    events: EventSource
    limiter: RateLimiter
    # Public crypto market data (spec 012 D1); None means the crypto screen answers 503.
    market: PublicCryptoData | None = None


def get_ctx(request: Request) -> ApiContext:
    ctx: ApiContext = request.app.state.ctx
    return ctx


__all__ = ["ApiContext", "RateLimiter", "get_ctx"]
