"""Test helpers for the engine wiring: an in-memory database seeded with a crypto bot, 400 days
of rising BTC bars and approved trading capital, a fake price feed, and a runtime on the
simulated broker. Used by the engine tests (pytest importlib mode can't share test modules)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from tradex_capital.book import Approval, CapitalBook
from tradex_core.clock import FixedClock
from tradex_core.market import AssetClass, Bar, InstrumentRef, InstrumentSpec, Timeframe
from tradex_core.settings import Settings
from tradex_db.bar_store import SqlBarStore
from tradex_db.base import Base
from tradex_db.models import Bot as BotRow
from tradex_db.models import BotStatus
from tradex_engine.execution_store import SqlLedgerStore
from tradex_engine.runtime import Runtime, build_runtime
from tradex_execution.simulated import SimulatedBroker
from tradex_execution.testing import RecordingEvents

D = Decimal
TUESDAY = datetime(2026, 12, 8, 15, tzinfo=UTC)  # trend rotation rebalances on Tuesdays
BTC = InstrumentRef("BTC/USD", "alpaca", AssetClass.CRYPTO)
SPEC = InstrumentSpec(BTC, "USD", D("0.01"), D("0.0001"), None)
BOT = "crypto-trend"


def make_db() -> Engine:
    engine = create_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return engine


def seed(db: Engine, *, autonomy: int = 2, capital: str = "10000") -> None:
    bars = SqlBarStore(db)
    bars.ensure_instrument(BTC, SPEC)
    start = TUESDAY - timedelta(days=400)
    rows = []
    for i in range(400):
        close = D(30_000) + D(50) * i + (D(300) if i % 2 else D(0))
        rows.append(Bar(start + timedelta(days=i), close, close + 200, close - 200, close, D(1000)))
    bars.upsert_bars(BTC, Timeframe.D1, rows)
    with Session(db) as s, s.begin():
        s.add(
            BotRow(
                name=BOT,
                strategy="trend_rotation",
                asset_class=AssetClass.CRYPTO,
                allocation=D(capital),
                allocation_currency="USD",
                max_open_positions=3,
                autonomy_level=autonomy,
                status=BotStatus.RUNNING,
                params={},
            )
        )
    book = CapitalBook("sim", "USD")
    book.deposit(D(capital), TUESDAY - timedelta(days=1))
    book.approve_to_trading(D(capital), TUESDAY - timedelta(days=1), Approval("me", True))
    SqlLedgerStore(db).save_new(book.ledger, "sim")


class Feed:
    """A price feed with one price for everything; ``fail`` makes it raise."""

    def __init__(self, price: str = "50000", fail: bool = False) -> None:
        self.price = D(price)
        self.fail = fail

    def latest_price(self, ref: InstrumentRef) -> tuple[Decimal, datetime]:
        if self.fail:
            raise ConnectionError("feed down")
        return self.price, TUESDAY - timedelta(seconds=5)


def sim_broker(cash: str = "10000") -> SimulatedBroker:
    return SimulatedBroker(clock=lambda: TUESDAY, cash=D(cash))


def runtime(
    db: Engine,
    broker: SimulatedBroker,
    feed: Feed | None = None,
    settings: Settings | None = None,
    events: RecordingEvents | None = None,
) -> Runtime:
    return build_runtime(
        db,
        settings or Settings(),
        broker=broker,
        prices=feed or Feed(),
        clock=FixedClock(TUESDAY),
        events=events if events is not None else RecordingEvents(),
    )
