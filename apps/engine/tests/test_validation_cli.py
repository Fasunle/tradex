import io
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy.engine import Engine

from tradex_backtest.simulator import EquityPoint
from tradex_db.snapshot_store import SqlSnapshotStore
from tradex_engine import validation_job
from tradex_engine.cli import main
from tradex_engine.validation_job import (
    STRATEGY_RETURNS_KEY,
    WALKFORWARD_PREFIX,
    finite,
    strategy_returns_payload,
)

RunCli = Callable[[list[str]], tuple[int, str]]


@pytest.fixture(autouse=True)
def _tiny_grids(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        validation_job,
        "DEFAULT_GRIDS",
        {
            "trend_rotation": {"top_n": (1, 2), "trend_ma": (50, 100)},
            "pullback_mr": {"entry_rsi": (5.0, 10.0), "horizon_bars": (3, 5)},
        },
    )


WF = ["walkforward", "--since", "2024-03-01", "--train-days", "150", "--test-days", "100"]


@pytest.mark.parametrize("strategy", ["trend_rotation", "pullback_mr"])
def test_walkforward_report(run: RunCli, strategy: str, tmp_path: Path) -> None:
    out = tmp_path / "wf.md"
    code, text = run([*WF, "--strategy", strategy, "--benchmark", "BTC/USD", "--out", str(out)])
    assert code == 0, text
    assert text.startswith(f"# Walk-forward: {strategy}")
    assert "## Out-of-sample" in text
    assert "## Folds" in text
    assert "## Robustness" in text
    assert "Parameter stability" in text
    assert out.read_text(encoding="utf-8") == text


def test_walkforward_with_risk_engine_and_errors(run: RunCli) -> None:
    code, text = run([*WF, "--strategy", "trend_rotation", "--risk-level", "moderate"])
    assert code == 0, text
    assert "risk engine (moderate)" in text
    code, text = run([*WF, "--strategy", "trend_rotation", "--objective", "luck"])
    assert code == 2
    assert "unknown objective" in text
    code, text = run(["walkforward", "--strategy", "trend_rotation", "--train-days", "5000"])
    assert code == 2
    assert "too short" in text


def test_heatmap_skipped_for_strategies_without_axes(
    run: RunCli,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(validation_job, "HEATMAP_AXES", {})
    code, text = run([*WF, "--strategy", "pullback_mr"])
    assert code == 0, text
    assert "## Robustness" not in text


def test_factor_report(run: RunCli, tmp_path: Path) -> None:
    out = tmp_path / "f.md"
    code, text = run(["factors", "--horizon", "10", "--step", "10", "--out", str(out)])
    assert code == 0, text
    assert "# Factor study: 3 instruments, 10-day forward returns" in text
    assert "Too few instruments" in text
    assert "| momentum |" in text
    assert out.exists()
    code, text = run(["factors", "--benchmark", "BTC/USD", "--since", "2024-06-01"])
    assert code == 0
    assert "2 instruments" in text
    code, text = run(["factors", "--symbols", "NOPE"])
    assert code == 2
    assert "no stored bars" in text


def test_format_factors_many_instruments() -> None:
    text = validation_job.format_factors([], 25, 21)
    assert "usable signal" in text


def test_report_survives_a_console_that_cannot_print_unicode(
    engine: object, tmp_path: Path
) -> None:
    """Regression: Windows consoles (cp1252) crashed on '→' after the run, losing the report."""
    raw = io.BytesIO()
    console = io.TextIOWrapper(raw, encoding="cp1252")
    out = tmp_path / "wf.md"
    code = main(
        [*WF, "--strategy", "pullback_mr", "--out", str(out)],
        engine_factory=lambda: engine,  # type: ignore[arg-type,return-value]
        out=console,
    )
    console.flush()
    assert code == 0
    assert "→" in out.read_text(encoding="utf-8")  # the file keeps the full text
    assert b"Walk-forward" in raw.getvalue()


def test_walkforward_stores_its_out_of_sample_returns_for_the_goal_wizard(
    run: RunCli, engine: Engine
) -> None:
    code, text = run([*WF, "--strategy", "trend_rotation", "--risk-level", "moderate"])
    assert code == 0, text
    snap = SqlSnapshotStore(engine).get(STRATEGY_RETURNS_KEY)
    assert snap is not None
    p = snap.payload
    assert (p["strategy"], p["risk_level"]) == ("trend_rotation", "moderate")
    assert p["start"] < p["end"]
    assert len(p["returns"]) >= 20
    assert all(isinstance(r, float) and r > -1 for r in p["returns"])
    assert 300 < p["periods_per_year"] < 400  # daily crypto bars, every calendar day


def test_returns_payload_needs_two_points_over_time() -> None:
    at = datetime(2026, 1, 1, tzinfo=UTC)
    same_time = [EquityPoint(at, Decimal(100), Decimal(0))] * 2
    for curve in ([], same_time):
        with pytest.raises(ValueError, match="too short"):
            strategy_returns_payload("x", None, curve)


def test_walkforward_keeps_the_latest_run_per_strategy_for_the_viewer(
    run: RunCli, engine: Engine
) -> None:
    for strategy in ("trend_rotation", "pullback_mr"):
        code, text = run([*WF, "--strategy", strategy])
        assert code == 0, text
    store = SqlSnapshotStore(engine)
    assert [s.key for s in store.with_prefix(WALKFORWARD_PREFIX)] == [
        "walkforward:pullback_mr",
        "walkforward:trend_rotation",
    ]
    snap = store.get("walkforward:trend_rotation")
    assert snap is not None
    p = snap.payload
    assert p["strategy"] == "trend_rotation"
    assert p["sizing"] == "equal weight, 5"
    assert p["objective"] == "sharpe"
    assert len(p["returns"]) == len(p["equity"]) - 1
    assert p["equity"][0]["ts"] == p["start"]
    assert isinstance(p["equity"][0]["equity"], str)  # money stays a Decimal string
    assert set(p["metrics"]) >= {"total_return", "sharpe", "max_drawdown", "trades"}
    assert len(p["folds"]) >= 1
    fold = p["folds"][0]
    assert fold["index"] == 1
    assert set(fold) == {
        "index",
        "train_start",
        "train_end",
        "test_start",
        "test_end",
        "params",
        "train_score",
        "test",
    }
    assert set(p["param_stability"]) == {"top_n", "trend_ma"}
    assert all(c["count"] >= 1 for c in p["param_stability"]["top_n"])
    # The goal wizard still reads the latest run of any strategy.
    latest = store.get(STRATEGY_RETURNS_KEY)
    assert latest is not None
    assert latest.payload["strategy"] == "pullback_mr"  # the last run


def test_non_finite_statistics_become_null() -> None:
    """JSON has no Infinity (profit factor with no losing trade) and Postgres JSONB refuses it."""
    assert finite(float("inf")) is None
    assert finite(float("nan")) is None
    assert finite(1.5) == 1.5
    assert finite(3) == 3
