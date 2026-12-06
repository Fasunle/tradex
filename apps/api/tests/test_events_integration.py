"""``RedisEventSource`` against a real Redis: uv run pytest -m integration (docker compose up)."""

import os
import uuid

import anyio
import pytest
import redis

from tradex_api.events import RedisEventSource

pytestmark = pytest.mark.integration

URL = os.environ.get("TRADEX_TEST_REDIS_URL", "redis://127.0.0.1:6379/15")


def test_reads_what_the_engine_writes() -> None:
    stream = f"tradex:test:{uuid.uuid4()}"
    writer = redis.Redis.from_url(URL, decode_responses=True)
    try:
        source = RedisEventSource(URL, stream=stream)

        async def scenario() -> None:
            assert await source.first_id() is None
            assert await source.read("0-0", 10) == []
            first = writer.xadd(stream, {"kind": "a", "at": "t", "payload": '{"bot_id": "b1"}'})
            writer.xadd(stream, {"kind": "b", "at": "t", "payload": "{}"})
            assert await source.first_id() == first
            events = await source.read("0-0", 10)
            assert [e.kind for e in events] == ["a", "b"]
            assert events[0].message()["bot_id"] == "b1"
            assert await source.last_id() == events[1].id
            assert await source.read(events[1].id, 10) == []
            await source.close()

        anyio.run(scenario)
    finally:
        writer.delete(stream)
        writer.close()
