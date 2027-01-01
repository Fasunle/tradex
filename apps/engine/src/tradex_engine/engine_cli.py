"""``tradex-engine run``: the 24/7 paper engine (spec 009).

    tradex-engine run [--risk-level moderate] [--benchmark SPY]

Builds the runtime (paper broker unless every live switch is on), runs the restart-safe
start-up, registers the jobs and blocks in the scheduler. Ctrl+C stops it cleanly.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol, TextIO

from sqlalchemy import Engine

from tradex_core.clock import Clock, SystemClock
from tradex_core.settings import Settings
from tradex_data.adapters.alpaca import AlpacaMarketData
from tradex_data.config import DataSettings
from tradex_db.bar_store import SqlBarStore
from tradex_db.session import make_engine
from tradex_engine.events import FanOutEvents, LogEventSink, RedisEventSink
from tradex_engine.execution_wiring import ExecutionConfigError, broker_check, build_broker
from tradex_engine.execution_wiring import live_execution_allowed as live_allowed
from tradex_engine.market_view import PriceFeed
from tradex_engine.runtime import build_runtime
from tradex_engine.scheduler import ET, register, schedule
from tradex_execution.broker import Broker
from tradex_execution.oms import EventSink
from tradex_risk.limits import RiskLevel

COMMAND = "run"


class Runner(Protocol):
    def add_job(self, func: Callable[[], None], trigger: Any, **kwargs: Any) -> Any: ...

    def start(self) -> None: ...


def _blocking_scheduler() -> Runner:
    from apscheduler.schedulers.blocking import BlockingScheduler  # noqa: PLC0415 - run only

    scheduler: Runner = BlockingScheduler(timezone=ET)
    return scheduler


def _redis_events(settings: Settings, clock: Clock) -> EventSink:
    import redis  # noqa: PLC0415 - only the running engine needs a Redis connection

    client = redis.Redis.from_url(settings.redis_url.get_secret_value(), socket_timeout=2)
    return RedisEventSink(client, clock.now)


@dataclass
class EngineDeps:
    broker: Callable[[], Broker] | None = None
    prices: Callable[[], PriceFeed] | None = None
    scheduler: Callable[[], Runner] = _blocking_scheduler
    events: Callable[[Settings, Clock], EventSink] = _redis_events
    research: Callable[[], object] = field(default=lambda: None)


def add_command(sub: Any) -> None:
    run = sub.add_parser(COMMAND, help="run the paper engine on its schedule (blocks)")
    run.add_argument(
        "--risk-level",
        choices=[r.value for r in RiskLevel],
        default=None,
        help="override the stored goals (default: your goals, else moderate)",
    )
    run.add_argument("--benchmark", default=None, help="regime filter symbol, e.g. SPY")


def run(
    args: argparse.Namespace,
    engine_factory: Callable[[], Engine] | None,
    stream: TextIO,
    clock: Clock | None,
    deps: EngineDeps,
) -> int:
    settings = Settings()
    clock = clock or SystemClock()
    db = engine_factory() if engine_factory else make_engine(settings)
    try:
        if deps.broker:
            broker = deps.broker()
        else:
            symbols = [ref.symbol for ref in SqlBarStore(db).list_instruments()]
            broker = build_broker(settings, DataSettings(), symbols=symbols)
    except ExecutionConfigError as exc:
        stream.write(f"{exc}\n")
        return 2
    check = broker_check(broker, live=live_allowed(settings))
    if not check.ok:
        stream.write(f"refusing to start: {check.detail}\n")
        return 1
    prices = deps.prices() if deps.prices else AlpacaMarketData.from_settings(DataSettings())
    events = FanOutEvents([LogEventSink(), deps.events(settings, clock)])
    name = (args.benchmark or "").upper()
    benchmark = next((r for r in SqlBarStore(db).list_instruments() if r.symbol == name), None)
    runtime = build_runtime(
        db,
        settings,
        broker=broker,
        prices=prices,
        clock=clock,
        events=events,
        risk_level=RiskLevel(args.risk_level) if args.risk_level else None,
        benchmark=benchmark,
        research=deps.research,
    )
    runtime.startup()
    scheduler = deps.scheduler()
    register(scheduler, schedule(runtime), events)
    mode = "LIVE" if live_allowed(settings) else "paper"
    stream.write(
        f"engine started ({mode}): {len(runtime.bots)} bot(s), "
        f"trading capital {runtime.book.trading_capital}\n"
    )
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        stream.write("engine stopped\n")
    return 0
