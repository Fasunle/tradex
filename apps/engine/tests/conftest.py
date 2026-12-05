"""Shared engine-CLI fixtures: an in-memory database with 500 days of synthetic crypto bars."""

import io
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import numpy as np
import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

from tradex_core.market import AssetClass, Bar, InstrumentRef, InstrumentSpec, Timeframe
from tradex_db.bar_store import SqlBarStore
from tradex_db.base import Base
from tradex_engine.cli import main

T0 = datetime(2024, 1, 1, tzinfo=UTC)


@pytest.fixture
def engine() -> Engine:
    eng = create_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.create_all(eng)
    store = SqlBarStore(eng)
    rng = np.random.default_rng(3)
    for i, sym in enumerate(["BTC/USD", "ETH/USD", "SOL/USD"]):
        ref = InstrumentRef(sym, "alpaca", AssetClass.CRYPTO)
        spec = (
            InstrumentSpec(ref, "USD", Decimal("0.01"), Decimal("0.0001"), None) if i == 0 else None
        )
        store.ensure_instrument(ref, spec)
        closes = 100 * np.exp(np.cumsum(0.002 + rng.normal(0, 0.03, 500)))
        bars = []
        prev = closes[0]
        for d, c in enumerate(closes):
            o, cl = Decimal(str(round(prev, 4))), Decimal(str(round(c, 4)))
            bars.append(
                Bar(
                    T0 + timedelta(days=d),
                    o,
                    max(o, cl) * Decimal("1.01"),
                    min(o, cl) * Decimal("0.99"),
                    cl,
                    Decimal(10),
                )
            )
            prev = c
        store.upsert_bars(ref, Timeframe.D1, bars)
    return eng


RunCli = Callable[[list[str]], tuple[int, str]]


@pytest.fixture
def run(engine: Engine) -> RunCli:
    """Run the CLI against the fixture database; returns (exit code, output)."""

    def _run(argv: list[str]) -> tuple[int, str]:
        out = io.StringIO()
        return main(argv, engine_factory=lambda: engine, out=out), out.getvalue()

    return _run
