"""Event sinks for the engine (spec 009): structured log, Redis stream, fan-out.

Every event goes to the log. The Redis stream ``tradex:events`` (capped) feeds the API's
WebSocket (Day 10). If Redis is down, trading continues: the event is still logged and one
``event_stream_down`` alert is logged until Redis recovers.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Any, Protocol

from tradex_execution.oms import EventSink

STREAM = "tradex:events"
MAX_LEN = 100_000

log = logging.getLogger("tradex.events")


class StreamClient(Protocol):
    # ``fields`` is Any because redis-py types it as a dict of wide unions (dict is invariant).
    def xadd(self, name: str, fields: Any, *, maxlen: int, approximate: bool) -> Any: ...


class LogEventSink:
    def emit(self, kind: str, payload: Mapping[str, Any]) -> None:
        log.info(kind, extra={"event": kind, "payload": dict(payload)})


class RedisEventSink:
    def __init__(
        self,
        client: StreamClient,
        clock: Callable[[], datetime],
        *,
        stream: str = STREAM,
        maxlen: int = MAX_LEN,
    ) -> None:
        self._client = client
        self._clock = clock
        self._stream = stream
        self._maxlen = maxlen
        self.down = False

    def emit(self, kind: str, payload: Mapping[str, Any]) -> None:
        fields = {
            "kind": kind,
            "at": self._clock().isoformat(),
            "payload": json.dumps(dict(payload), default=str, sort_keys=True),
        }
        try:
            self._client.xadd(self._stream, fields, maxlen=self._maxlen, approximate=True)
        # Any Redis failure (connection, timeout, OOM) must not stop trading.
        except Exception as exc:
            if not self.down:
                log.error("event_stream_down", extra={"error": type(exc).__name__})
            self.down = True
            return
        if self.down:
            log.info("event_stream_recovered")
        self.down = False


class AuditEvents:
    """Writes every event it gets to the audit log. Only for events that must leave a trace,
    like a bot hitting a loss limit (spec 015)."""

    def __init__(
        self,
        append: Callable[[str, str, dict[str, Any], datetime], object],
        clock: Callable[[], datetime],
    ) -> None:
        self._append = append
        self._clock = clock

    def emit(self, kind: str, payload: Mapping[str, Any]) -> None:
        self._append("engine", kind, dict(payload), self._clock())


class FanOutEvents:
    def __init__(self, sinks: Sequence[EventSink]) -> None:
        self._sinks = tuple(sinks)

    def emit(self, kind: str, payload: Mapping[str, Any]) -> None:
        for sink in self._sinks:
            sink.emit(kind, payload)
