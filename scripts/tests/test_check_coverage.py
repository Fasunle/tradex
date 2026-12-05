import importlib.util
import json
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "check_coverage", Path(__file__).parent.parent / "check_coverage.py"
)
assert _spec
assert _spec.loader
cc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cc)

GLOBS = ["packages/py/core/src/tradex_core/money.py", "packages/py/risk/src/**"]


def _file(lines: int, covered: int, branches: int = 0, cov_br: int = 0) -> dict:  # type: ignore[type-arg]
    return {
        "summary": {
            "num_statements": lines,
            "covered_lines": covered,
            "num_branches": branches,
            "covered_branches": cov_br,
        }
    }


def test_passes_when_all_above_thresholds() -> None:
    report = {
        "files": {
            "packages/py/core/src/tradex_core/money.py": _file(100, 96),
            "apps/api/src/tradex_api/main.py": _file(10, 9),
        }
    }
    assert cc.check(report, 80, 95, GLOBS) == []


def test_money_path_below_95_fails_even_if_package_ok() -> None:
    report = {
        "files": {
            "packages/py/core/src/tradex_core/money.py": _file(100, 94),
            "packages/py/core/src/tradex_core/x.py": _file(100, 100),
        }
    }
    assert cc.check(report, 80, 95, GLOBS) == [
        "money path packages/py/core/src/tradex_core/money.py: 94.0% < 95%"
    ]


def test_package_below_80_fails_and_windows_paths_normalized() -> None:
    windows_path = "\\".join(["apps", "api", "src", "tradex_api", "main.py"])
    report = {"files": {windows_path: _file(10, 5, 10, 10)}}
    assert cc.check(report, 80, 95, GLOBS) == ["package apps/api: 75.0% < 80%"]


def test_empty_file_counts_as_full() -> None:
    assert (
        cc.check({"files": {"packages/py/risk/src/r/__init__.py": _file(0, 0)}}, 80, 95, GLOBS)
        == []
    )


def test_load_config_reads_repo_pyproject() -> None:
    default, money, globs = cc.load_config(Path(__file__).parents[2] / "pyproject.toml")
    assert (default, money) == (80.0, 95.0)
    assert any("money.py" in g for g in globs)


def test_main_exit_codes(tmp_path: Path) -> None:
    good = tmp_path / "good.json"
    good.write_text(json.dumps({"files": {"apps/api/src/a.py": _file(10, 10)}}))
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"files": {"apps/api/src/a.py": _file(10, 1)}}))
    assert cc.main(["x", str(good)]) == 0
    assert cc.main(["x", str(bad)]) == 1
