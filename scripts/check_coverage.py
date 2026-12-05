"""Enforce per-path coverage minimums (ai-docs/10 §1, §2a).

coverage.py only supports one global threshold. This script reads ``coverage.json`` and checks:
- every package (``packages/py/<pkg>/src`` or ``apps/<app>/src``) >= default (80%)
- every file matching a money glob >= money_paths (95%)

Usage: uv run coverage json && uv run python scripts/check_coverage.py [coverage.json]
"""

from __future__ import annotations

import json
import re
import sys
import tomllib
from fnmatch import fnmatch
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_PKG_RE = re.compile(r"^((?:packages/py|apps)/[^/]+)/src/")


def load_config(pyproject: Path) -> tuple[float, float, list[str]]:
    cfg = tomllib.loads(pyproject.read_text(encoding="utf-8"))["tool"]["tradex"]["coverage"]
    return float(cfg["default"]), float(cfg["money_paths"]), list(cfg["money_globs"])


def _pct(covered: int, total: int) -> float:
    return 100.0 if total == 0 else 100.0 * covered / total


def check(report: dict, default: float, money: float, money_globs: list[str]) -> list[str]:  # type: ignore[type-arg]
    """Return human-readable failures (empty = pass).

    Line + branch coverage are combined, like coverage.py does.
    """
    failures: list[str] = []
    per_pkg: dict[str, list[int]] = {}
    for raw_path, data in report["files"].items():
        path = raw_path.replace("\\", "/")
        s = data["summary"]
        covered = s["covered_lines"] + s.get("covered_branches", 0)
        total = s["num_statements"] + s.get("num_branches", 0)
        if any(fnmatch(path, g) for g in money_globs) and _pct(covered, total) < money:
            failures.append(f"money path {path}: {_pct(covered, total):.1f}% < {money:.0f}%")
        m = _PKG_RE.match(path)
        if m:
            acc = per_pkg.setdefault(m.group(1), [0, 0])
            acc[0] += covered
            acc[1] += total
    for pkg, (covered, total) in sorted(per_pkg.items()):
        if _pct(covered, total) < default:
            failures.append(f"package {pkg}: {_pct(covered, total):.1f}% < {default:.0f}%")
    return failures


def main(argv: list[str]) -> int:
    report_path = Path(argv[1]) if len(argv) > 1 else ROOT / "coverage.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    failures = check(report, *load_config(ROOT / "pyproject.toml"))
    for f in failures:
        print(f"FAIL {f}")  # noqa: T201
    if not failures:
        print("coverage per-path gates: OK")  # noqa: T201
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
