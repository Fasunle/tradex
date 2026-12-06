"""``WS /ws/events`` (spec 010): origin + session checks, snapshot, live events, resume/resync."""

from datetime import timedelta
from typing import Any

import pytest
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

from tradex_api.events import StreamEvent, parse_id, to_event
from tradex_api.routers.ws import CLOSE_FORBIDDEN, CLOSE_UNAUTHORIZED
from tradex_api.testing import ORIGIN, Rig


def connect(rig: Rig, query: str = "", origin: str = ORIGIN) -> Any:
    token = rig.client.cookies.get("tradex_session") or ""
    return rig.client.websocket_connect(
        f"/ws/events{query}",
        headers={"origin": origin, "cookie": f"tradex_session={token}"},
    )


def next_non_ping(ws: WebSocketTestSession) -> dict[str, Any]:
    while True:
        message: dict[str, Any] = ws.receive_json()
        if message["type"] != "ping":
            return message


def drain(ws: WebSocketTestSession) -> None:
    """Read until the server closes the socket (raises ``WebSocketDisconnect``)."""
    while True:
        ws.receive_json()


def test_wrong_origin_is_refused(signed_in: Rig) -> None:
    with pytest.raises(WebSocketDisconnect) as exc, connect(signed_in, origin="https://evil"):
        pass
    assert exc.value.code == CLOSE_FORBIDDEN


def test_no_session_is_refused(rig: Rig) -> None:
    with pytest.raises(WebSocketDisconnect) as exc, connect(rig):
        pass
    assert exc.value.code == CLOSE_UNAUTHORIZED


def test_snapshot_then_live_events_tagged_by_bot(signed_in: Rig) -> None:
    signed_in.events.add("engine_started", {"bots": ["b1"]})  # before connect: not replayed
    with connect(signed_in) as ws:
        snap = ws.receive_json()
        assert snap["type"] == "snapshot"
        assert snap["portfolio"] is None  # the engine hasn't published yet
        assert snap["bots"] == []
        assert snap["proposals"] == []
        signed_in.events.add("order_filled", {"bot_id": "b1", "symbol": "BTC/USD"})
        signed_in.events.add("reconciliation_mismatch", {"detail": "x"})
        first = next_non_ping(ws)
        assert first["kind"] == "order_filled"
        assert first["bot_id"] == "b1"
        assert first["id"] == "2-0"
        second = next_non_ping(ws)
        assert second["bot_id"] is None


def test_resume_from_a_known_id_skips_the_snapshot(signed_in: Rig) -> None:
    for i in range(3):
        signed_in.events.add("tick", {"n": i})
    with connect(signed_in, "?last_id=1-0") as ws:
        assert next_non_ping(ws)["payload"] == {"n": 1}
        assert next_non_ping(ws)["payload"] == {"n": 2}


def test_resync_when_the_id_was_trimmed_or_is_garbage(signed_in: Rig) -> None:
    for i in range(5):
        signed_in.events.add("tick", {"n": i})
    signed_in.events.trim(2)  # 4-0 and 5-0 remain
    with connect(signed_in, "?last_id=2-0") as ws:
        assert ws.receive_json()["type"] == "resync"
        signed_in.events.add("tick", {"n": 5})
        assert next_non_ping(ws)["payload"] == {"n": 5}  # only events after the snapshot
    with connect(signed_in, "?last_id=nonsense") as ws:
        assert ws.receive_json()["type"] == "resync"


def test_resync_on_an_empty_stream(signed_in: Rig) -> None:
    with connect(signed_in, "?last_id=7-0") as ws:
        assert ws.receive_json()["type"] == "resync"


def test_pings_when_idle_and_closes_when_the_session_ends(signed_in: Rig) -> None:
    with connect(signed_in) as ws:
        ws.receive_json()
        assert ws.receive_json() == {"type": "ping"}
        signed_in.clock.advance(timedelta(minutes=31))  # idle: the socket doesn't touch it
        with pytest.raises(WebSocketDisconnect) as exc:
            drain(ws)
        assert exc.value.code == CLOSE_UNAUTHORIZED


def test_snapshot_includes_portfolio(signed_in: Rig) -> None:
    state = {
        "mode": "paper",
        "cash": "100",
        "equity": "100",
        "trading_capital": "100",
        "day_start_equity": "100",
        "positions": [],
        "breakers": {},
        "bots": [],
        "pending_approvals": 0,
    }
    signed_in.ctx.snapshots.put("state", state, signed_in.clock.now())
    with connect(signed_in) as ws:
        snap = ws.receive_json()
        assert snap["portfolio"]["equity"] == "100"


def test_stream_ids_and_event_parsing() -> None:
    assert parse_id("1700000000000-3") == (1_700_000_000_000, 3)
    assert parse_id("5") == (5, 0)
    assert parse_id("x-1") is None
    assert parse_id("1-x") is None
    e = to_event("1-0", {"kind": "k", "at": "t", "payload": '{"bot_id": 7}'})
    assert e.message()["bot_id"] is None  # only string ids count
    assert to_event("1-0", {"payload": "not json"}).payload == {"raw": "not json"}
    assert to_event("1-0", {"payload": "[1, 2]"}).payload == {"value": [1, 2]}
    assert to_event("1-0", {}) == StreamEvent("1-0", "unknown", "", {})
