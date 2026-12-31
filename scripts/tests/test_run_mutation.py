import importlib.util
import subprocess
import tomllib
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "run_mutation", Path(__file__).parent.parent / "run_mutation.py"
)
assert _spec
assert _spec.loader
rm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rm)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "pyproject.toml").write_text(
        '[tool.tradex.mutation]\npackages = ["risk", "capital"]\n', encoding="utf-8"
    )
    for name in ("risk", "capital", "data"):
        package = tmp_path / "packages" / "py" / name
        (package / "src" / f"tradex_{name}").mkdir(parents=True)
        (package / "src" / f"tradex_{name}" / "__init__.py").touch()
        (package / "tests").mkdir()
        (package / "tests" / "test_properties.py").touch()
    return tmp_path


def files(folder: Path) -> set[str]:
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}


def test_stage_merges_only_the_listed_packages_and_drops_old_runs(repo: Path) -> None:
    stale = repo / rm.STAGE / "mutants" / "old.py"
    stale.parent.mkdir(parents=True)
    stale.touch()
    assert files(rm.stage(repo)) == {
        "pyproject.toml",
        "src/tradex_risk/__init__.py",
        "src/tradex_capital/__init__.py",
        "tests/risk/test_properties.py",
        "tests/capital/test_properties.py",
    }


@pytest.mark.parametrize(("codes", "expected", "calls"), [([0, 0], 0, 2), ([3], 3, 1)])
def test_main_runs_mutmut_in_the_stage_and_stops_on_failure(
    repo: Path, monkeypatch: pytest.MonkeyPatch, codes: list[int], expected: int, calls: int
) -> None:
    seen: list[tuple[list[str], Path]] = []

    def run(cmd: list[str], *, cwd: Path, check: bool) -> subprocess.CompletedProcess[str]:
        assert not check
        seen.append((cmd[3:], cwd))
        return subprocess.CompletedProcess(cmd, codes[len(seen) - 1])

    monkeypatch.setattr(rm.subprocess, "run", run)
    assert rm.main(["--max-children", "2"], root=repo) == expected
    assert len(seen) == calls
    assert seen[0] == (["run", "--max-children", "2"], repo / rm.STAGE)


def test_every_configured_package_is_a_money_path() -> None:
    tradex = tomllib.loads((rm.ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"][
        "tradex"
    ]
    for name in tradex["mutation"]["packages"]:
        assert f"packages/py/{name}/src/**" in tradex["coverage"]["money_globs"]
        assert (rm.ROOT / "packages" / "py" / name / "tests").is_dir()
