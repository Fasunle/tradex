import importlib.util
import json
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "check_mutation", Path(__file__).parent.parent / "check_mutation.py"
)
assert _spec
assert _spec.loader
cm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cm)


def test_score_counts_untested_mutants_as_survivors() -> None:
    assert cm.score({"killed": 80, "timeout": 5, "survived": 10, "no_tests": 5, "skipped": 9}) == (
        85.0,
        100,
    )
    assert cm.score({}) == (100.0, 0)


def write(tmp_path: Path, stats: dict[str, int]) -> Path:
    p = tmp_path / "stats.json"
    p.write_text(json.dumps(stats), encoding="utf-8")
    return p


def test_gate_passes_and_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cm.main([str(write(tmp_path, {"killed": 90, "survived": 10}))]) == 0
    assert "90.0%" in capsys.readouterr().out
    assert cm.main([str(write(tmp_path, {"killed": 80, "survived": 20}))]) == 1
    assert cm.main([str(write(tmp_path, {"killed": 80, "survived": 20})), "--min", "75"]) == 0


def test_missing_or_empty_stats_fail(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cm.main([str(tmp_path / "nope.json")]) == 1
    assert cm.main([str(write(tmp_path, {}))]) == 1
    assert "no mutants" in capsys.readouterr().out
