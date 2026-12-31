"""Run mutmut on the money packages (ai-docs/10 §2a).

mutmut only imports mutated code from ``./`` or ``./src``. Here every package has its own
``packages/py/<name>/src``, so tests would import the unmutated originals. This copies the
packages in ``[tool.tradex.mutation]`` into one plain project (``src/`` + ``tests/<name>/``)
and runs mutmut there with the repo's own ``pyproject.toml``.

Usage (CI, Linux; the version is pinned in .github/workflows/ci.yml):
    uv run --with mutmut==<version> python scripts/run_mutation.py [--max-children 4]
    uv run python scripts/check_mutation.py build/mutation/mutants/mutmut-cicd-stats.json
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STAGE = Path("build/mutation")
_IGNORE = shutil.ignore_patterns("__pycache__")


def stage(root: Path) -> Path:
    """Copy the money packages into a fresh single-``src`` project and return its folder."""
    pyproject = root / "pyproject.toml"
    config = tomllib.loads(pyproject.read_text(encoding="utf-8"))["tool"]["tradex"]["mutation"]
    target = root / STAGE
    if target.exists():
        shutil.rmtree(target)
    for name in config["packages"]:
        package = root / "packages" / "py" / name
        shutil.copytree(package / "src", target / "src", ignore=_IGNORE, dirs_exist_ok=True)
        shutil.copytree(package / "tests", target / "tests" / name, ignore=_IGNORE)
    shutil.copy2(pyproject, target / "pyproject.toml")
    return target


def main(argv: list[str] | None = None, *, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-children", type=int, default=4)
    args = parser.parse_args(argv)
    target = stage(root)
    mutmut = [sys.executable, "-m", "mutmut"]
    for command in (["run", "--max-children", str(args.max_children)], ["export-cicd-stats"]):
        code = subprocess.run([*mutmut, *command], cwd=target, check=False).returncode  # noqa: S603
        if code != 0:
            return code
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
