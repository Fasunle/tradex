import io
from collections.abc import Callable
from pathlib import Path

import pytest

from tradex_engine import validation_job
from tradex_engine.cli import main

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
