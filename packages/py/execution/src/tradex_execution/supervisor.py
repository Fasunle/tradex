"""Per-bot isolation: bots run concurrently; one that raises is halted, the others carry on."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping

from tradex_execution.oms import EventSink

_MIN_REASON = 10


class BotSupervisor:
    def __init__(self, events: EventSink) -> None:
        self._events = events
        self._halted: dict[str, str] = {}

    @property
    def halted(self) -> Mapping[str, str]:
        return dict(self._halted)

    async def run_cycle(self, steps: Mapping[str, Callable[[], Awaitable[None]]]) -> list[str]:
        """Run one step per bot concurrently. Returns the bots that ran cleanly."""
        active = {bot: step for bot, step in steps.items() if bot not in self._halted}
        results = await asyncio.gather(*(s() for s in active.values()), return_exceptions=True)
        ok = []
        for bot, result in zip(active, results, strict=True):
            if isinstance(result, BaseException):
                if not isinstance(result, Exception):  # CancelledError, KeyboardInterrupt
                    raise result
                self._halted[bot] = f"{type(result).__name__}: {result}"
                self._events.emit("bot_halted", {"bot_id": bot, "error": self._halted[bot]})
            else:
                ok.append(bot)
        return ok

    def resume(self, bot_id: str, reason: str) -> None:
        if len(reason.strip()) < _MIN_REASON:
            raise ValueError("a written reason (10+ characters) is required to resume a bot")
        if self._halted.pop(bot_id, None) is not None:
            self._events.emit("bot_resumed", {"bot_id": bot_id, "reason": reason.strip()})

    def forget(self, bot_id: str) -> None:
        """Drop a deleted bot's halt (spec 013). Not a resume: the bot is gone."""
        self._halted.pop(bot_id, None)
