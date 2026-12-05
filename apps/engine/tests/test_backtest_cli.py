import io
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


def run(argv: list[str], engine: Engine) -> tuple[int, str]:
    out = io.StringIO()
    return main(argv, engine_factory=lambda: engine, out=out), out.getvalue()


@pytest.mark.parametrize("strategy", ["trend_rotation", "pullback_mr"])
def test_backtest_runs_on_stored_bars(engine: Engine, strategy: str) -> None:
    code, text = run(
        [
            "backtest",
            "--strategy",
            strategy,
            "--since",
            "2024-09-01",
            "--benchmark",
            "BTC/USD",
            "--max-positions",
            "2",
        ],
        engine,
    )
    assert code == 0, text
    assert f"strategy {strategy}" in text
    assert "max drawdown" in text
    assert "assumption: alpaca:ETH/USD" in text  # no stored rules -> backtest default, reported
    assert "assumption: alpaca:BTC/USD" not in text


def test_backtest_symbol_filter_and_errors(engine: Engine) -> None:
    code, text = run(
        [
            "backtest",
            "--strategy",
            "trend_rotation",
            "--symbols",
            "eth/usd",
            "--benchmark",
            "BTC/USD",
        ],
        engine,
    )
    assert code == 0, text
    code, text = run(["backtest", "--strategy", "trend_rotation", "--symbols", "NOPE"], engine)
    assert code == 2
    assert "no stored bars" in text


def test_backtest_without_bars_for_timeframe_is_a_clean_error(engine: Engine) -> None:
    code, text = run(["backtest", "--strategy", "pullback_mr", "--timeframe", "1h"], engine)
    assert code == 2
    assert "no stored bars" in text


def test_backtest_with_the_risk_engine_sizer(engine: Engine) -> None:
    code, text = run(
        [
            "backtest",
            "--strategy",
            "trend_rotation",
            "--since",
            "2024-09-01",
            "--benchmark",
            "BTC/USD",
            "--risk-level",
            "conservative",
        ],
        engine,
    )
    assert code == 0, text
    assert "strategy trend_rotation" in text
    with pytest.raises(SystemExit, match="2"):
        run(["backtest", "--strategy", "trend_rotation", "--risk-level", "yolo"], engine)
