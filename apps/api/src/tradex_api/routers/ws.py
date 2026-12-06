"""``WS /ws/events``: a snapshot, then live engine events tagged by bot (spec 010).

- The handshake must come from the dashboard origin and carry a valid session cookie.
- First message: ``snapshot`` (portfolio, bots, pending proposals).
- Reconnect with ``?last_id=<id>``: if that id is still in the capped stream the server resumes
  right after it; otherwise it sends a fresh snapshot with ``type: "resync"``.
- When nothing happens a ``ping`` goes out, which also notices closed connections. The session
  is re-checked every minute (without resetting its idle timer).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import anyio
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from tradex_api import queries
from tradex_api.auth.deps import SESSION_COOKIE
from tradex_api.context import ApiContext
from tradex_api.events import parse_id
from tradex_api.routers.portfolio import STATE_KEY

SESSION_RECHECK = timedelta(minutes=1)
CLOSE_UNAUTHORIZED = 4401  # app-defined close codes (4000-4999)
CLOSE_FORBIDDEN = 4403

router = APIRouter(tags=["events"])


@dataclass(frozen=True, slots=True)
class WsConfig:
    block_ms: int = 5_000  # how long one XREAD waits before a ping


def snapshot(ctx: ApiContext, kind: str) -> dict[str, Any]:
    state = ctx.snapshots.get(STATE_KEY)
    try:
        portfolio = queries.portfolio(state, ctx.db, ctx.clock.now()).model_dump(mode="json")
    except queries.EngineStateMissingError:
        portfolio = None
    return {
        "type": kind,
        "portfolio": portfolio,
        "bots": [b.model_dump(mode="json") for b in queries.bots(ctx.db, state)],
        "proposals": [
            p.model_dump(mode="json") for p in queries.proposals(ctx.db, status="pending")
        ],
    }


async def _resume_point(ctx: ApiContext, last_id: str | None) -> str | None:
    """``last_id`` if the stream still holds everything after it, else None (resync)."""
    wanted = parse_id(last_id) if last_id else None
    if wanted is None:
        return None
    first = await ctx.events.first_id()
    oldest = parse_id(first) if first else None
    # Nothing after ``last_id`` was trimmed only if the oldest kept entry is at or before it
    # (ids can jump, so "the next id" is unknowable); an empty stream can't prove anything.
    if oldest is None or oldest > wanted:
        return None
    return last_id


async def _session_ok(ctx: ApiContext, token: str | None) -> bool:
    if not token or ctx.auth is None:
        return False
    auth = ctx.auth
    info = await anyio.to_thread.run_sync(lambda: auth.session(token, touch=False))
    return info is not None


@router.websocket("/ws/events")
async def events(websocket: WebSocket) -> None:
    ctx: ApiContext = websocket.app.state.ctx
    config: WsConfig = websocket.app.state.ws
    token = websocket.cookies.get(SESSION_COOKIE)
    if websocket.headers.get("origin") != ctx.api.api_origin:
        await websocket.close(code=CLOSE_FORBIDDEN)
        return
    if not await _session_ok(ctx, token):
        await websocket.close(code=CLOSE_UNAUTHORIZED)
        return
    await websocket.accept()
    cursor = await _resume_point(ctx, websocket.query_params.get("last_id"))
    try:
        if cursor is None:
            # Take the cursor *before* the snapshot: an event in between is sent twice rather
            # than lost (events are notifications; the snapshot is the truth).
            cursor = await ctx.events.last_id() or "0-0"
            kind = "resync" if websocket.query_params.get("last_id") else "snapshot"
            await websocket.send_json(await anyio.to_thread.run_sync(snapshot, ctx, kind))
        checked: datetime = ctx.clock.now()
        while True:
            if ctx.clock.now() - checked >= SESSION_RECHECK:
                if not await _session_ok(ctx, token):
                    await websocket.close(code=CLOSE_UNAUTHORIZED)
                    return
                checked = ctx.clock.now()
            batch = await ctx.events.read(cursor, config.block_ms)
            for event in batch:
                await websocket.send_json(event.message())
                cursor = event.id
            if not batch:
                await websocket.send_json({"type": "ping"})
    except WebSocketDisconnect:
        return


__all__ = ["WsConfig", "router", "snapshot"]
