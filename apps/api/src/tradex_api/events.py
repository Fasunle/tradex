"""Reading the engine's event stream (Redis ``tradex:events``) for the WebSocket (spec 010).

``EventSource`` is a protocol so tests use an in-memory stream. Stream ids are Redis ids
(``<ms>-<seq>``), compared numerically.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Protocol

STREAM = "tradex:events"  # the engine writes here (tradex_engine.events.STREAM)


@dataclass(frozen=True, slots=True)
class StreamEvent:
    id: str
    kind: str
    at: str
    payload: dict[str, Any]

    def message(self) -> dict[str, Any]:
        bot_id = self.payload.get("bot_id")
        return {
            "type": "event",
            "id": self.id,
            "kind": self.kind,
            "at": self.at,
            "bot_id": bot_id if isinstance(bot_id, str) else None,
            "payload": self.payload,
        }


def parse_id(stream_id: str) -> tuple[int, int] | None:
    ms, _, seq = stream_id.partition("-")
    if not ms.isdigit() or (seq and not seq.isdigit()):
        return None
    return int(ms), int(seq or 0)


def to_event(stream_id: str, fields: dict[str, str]) -> StreamEvent:
    try:
        payload = json.loads(fields.get("payload", "{}"))
    except json.JSONDecodeError:
        payload = {"raw": fields.get("payload", "")}
    if not isinstance(payload, dict):
        payload = {"value": payload}
    return StreamEvent(stream_id, fields.get("kind", "unknown"), fields.get("at", ""), payload)


class EventSource(Protocol):
    async def first_id(self) -> str | None:
        """Oldest id still in the (capped) stream, or None if it's empty."""
        ...

    async def last_id(self) -> str | None:
        """Newest id in the stream, or None if it's empty."""
        ...

    async def read(self, after: str, block_ms: int) -> list[StreamEvent]:
        """Events strictly after ``after``, waiting up to ``block_ms`` for the first."""
        ...


class RedisEventSource:
    """XREAD over one shared connection pool (redis-py connects lazily, on first use)."""

    def __init__(self, url: str, stream: str = STREAM) -> None:
        from redis.asyncio import Redis  # noqa: PLC0415 - only the running API needs Redis

        # The block timeout is passed per read; the socket timeout must outlast it.
        self._redis: Any = Redis.from_url(url, decode_responses=True, socket_timeout=30)
        self._stream = stream

    # The methods below need a live Redis: covered by the integration suite, not unit tests.
    async def first_id(self) -> str | None:  # pragma: no cover - needs Redis
        rows = await self._redis.xrange(self._stream, count=1)
        return str(rows[0][0]) if rows else None

    async def last_id(self) -> str | None:  # pragma: no cover - needs Redis
        rows = await self._redis.xrevrange(self._stream, count=1)
        return str(rows[0][0]) if rows else None

    async def read(self, after: str, block_ms: int) -> list[StreamEvent]:  # pragma: no cover
        rows = await self._redis.xread({self._stream: after}, block=block_ms, count=100)
        return [to_event(str(i), dict(f)) for _, entries in rows or [] for i, f in entries]

    async def close(self) -> None:  # pragma: no cover - needs Redis
        await self._redis.aclose()


__all__ = ["STREAM", "EventSource", "RedisEventSource", "StreamEvent", "parse_id", "to_event"]
