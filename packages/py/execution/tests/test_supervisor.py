import asyncio

import pytest

from tradex_execution.supervisor import BotSupervisor
from tradex_execution.testing import FakeGate, RecordingEvents


def test_one_bot_failing_halts_only_that_bot() -> None:
    events = RecordingEvents()
    sup = BotSupervisor(events)
    ran: list[str] = []

    async def good() -> None:
        ran.append("good")

    async def bad() -> None:
        raise RuntimeError("boom")

    steps = {"a": good, "b": bad}
    assert asyncio.run(sup.run_cycle(steps)) == ["a"]
    assert sup.halted == {"b": "RuntimeError: boom"}
    assert events.kinds() == ["bot_halted"]
    assert asyncio.run(sup.run_cycle(steps)) == ["a"]  # b stays halted
    assert ran == ["good", "good"]
    with pytest.raises(ValueError, match="reason"):
        sup.resume("b", "ok")
    sup.resume("b", "fixed the data feed")
    sup.resume("a", "not halted, nothing happens")
    assert events.kinds() == ["bot_halted", "bot_resumed"]
    assert sup.halted == {}


def test_cancellation_is_not_swallowed() -> None:
    sup = BotSupervisor(RecordingEvents())

    async def cancelled() -> None:
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(sup.run_cycle({"a": cancelled}))


def test_fake_gate_resolves_only_open_reservations() -> None:
    gate = FakeGate(open={"r1"})
    assert not gate.commit("nope")
    assert not gate.release("nope")
    assert gate.commit("r1")
    assert not gate.release("r1")  # already resolved


def test_forget_drops_a_deleted_bots_halt_quietly() -> None:
    events = RecordingEvents()
    sup = BotSupervisor(events)

    async def bad() -> None:
        raise RuntimeError("boom")

    asyncio.run(sup.run_cycle({"b": bad}))
    sup.forget("b")
    sup.forget("never-halted")
    assert sup.halted == {}
    assert events.kinds() == ["bot_halted"]  # no "resumed": the bot is gone, not resumed
