"""The engine's job schedule (doc 02 §5, spec 009). Times are US/Eastern.

Every job runs with ``max_instances=1`` and ``coalesce=True``: a slow job never overlaps itself
and missed runs collapse into one. A job that raises is logged and emitted as an event; the
scheduler keeps going.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from apscheduler.triggers.base import BaseTrigger
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from tradex_execution.oms import EventSink

ET = "America/New_York"
MISFIRE_GRACE_SECONDS = 300

log = logging.getLogger("tradex.scheduler")


class EngineJobs(Protocol):
    def crypto_cycle(self) -> None: ...

    def equity_cycle(self) -> None: ...

    def sync_orders(self) -> None: ...

    def reconcile(self) -> None: ...

    def expire_approvals(self) -> None: ...

    def research_nightly(self) -> None: ...

    def daily_summary(self) -> None: ...

    def process_commands(self) -> None: ...

    def publish_state(self) -> None: ...

    def advance_test_trade(self) -> None: ...


class Scheduler(Protocol):
    def add_job(self, func: Callable[[], None], trigger: BaseTrigger, **kwargs: Any) -> Any: ...


@dataclass(frozen=True, slots=True)
class Job:
    id: str
    func: Callable[[], None]
    trigger: BaseTrigger


def schedule(jobs: EngineJobs) -> list[Job]:
    weekdays = "mon-fri"
    return [
        Job("crypto_cycle", jobs.crypto_cycle, IntervalTrigger(hours=4, timezone=ET)),
        Job(
            "equity_cycle",
            jobs.equity_cycle,
            CronTrigger(day_of_week=weekdays, hour=9, minute=35, timezone=ET),
        ),
        Job("sync_orders", jobs.sync_orders, IntervalTrigger(minutes=1, timezone=ET)),
        # Crypto trades 24/7, so reconciliation runs around the clock (stocks simply don't move
        # outside market hours).
        Job("reconcile", jobs.reconcile, IntervalTrigger(minutes=5, timezone=ET)),
        Job("expire_approvals", jobs.expire_approvals, IntervalTrigger(minutes=1, timezone=ET)),
        Job("research_nightly", jobs.research_nightly, CronTrigger(hour=19, minute=0, timezone=ET)),
        # Dashboard commands (spec 010): approvals, pause/flatten/halt, capital.
        Job("process_commands", jobs.process_commands, IntervalTrigger(seconds=2, timezone=ET)),
        # Does nothing unless a test trade is active (spec 016).
        Job(
            "advance_test_trade",
            jobs.advance_test_trade,
            IntervalTrigger(seconds=10, timezone=ET),
        ),
        Job("publish_state", jobs.publish_state, IntervalTrigger(minutes=1, timezone=ET)),
        Job(
            "daily_summary",
            jobs.daily_summary,
            CronTrigger(day_of_week=weekdays, hour=16, minute=15, timezone=ET),
        ),
    ]


def guarded(job_id: str, func: Callable[[], None], events: EventSink) -> Callable[[], None]:
    """Run ``func``; log and emit a failure instead of letting it escape into the scheduler."""

    def run() -> None:
        try:
            func()
        except Exception as exc:  # one job's bug must not stop the others
            log.exception("job_failed", extra={"job": job_id})
            events.emit("job_failed", {"job": job_id, "error": f"{type(exc).__name__}: {exc}"})

    return run


def register(scheduler: Scheduler, jobs: list[Job], events: EventSink) -> None:
    for job in jobs:
        scheduler.add_job(
            guarded(job.id, job.func, events),
            job.trigger,
            id=job.id,
            name=job.id,
            max_instances=1,
            coalesce=True,
            replace_existing=True,
            misfire_grace_time=MISFIRE_GRACE_SECONDS,
        )
