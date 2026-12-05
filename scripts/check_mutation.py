"""Enforce the mutation-score minimum on money paths (ai-docs/10 §2a: >= 85%).

Reads the stats file written by ``mutmut export-cicd-stats`` (mutmut 3). Score =
killed (incl. timeouts) / mutants that ran. Mutants without covering tests count as survivors,
so untested code can't raise the score.

Usage (CI, Linux only; mutmut doesn't run on Windows):
    uv run --with mutmut mutmut run
    uv run --with mutmut mutmut export-cicd-stats
    uv run python scripts/check_mutation.py [mutants/mutmut-cicd-stats.json] [--min 85]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

DEFAULT_STATS = Path("mutants/mutmut-cicd-stats.json")
DEFAULT_MIN = 85.0


def score(stats: dict[str, int]) -> tuple[float, int]:
    """(score %, mutants counted). Skipped mutants are excluded; no-tests count as survived."""
    killed = stats.get("killed", 0) + stats.get("timeout", 0)
    survived = stats.get("survived", 0) + stats.get("no_tests", 0) + stats.get("suspicious", 0)
    counted = killed + survived
    return (100.0 if counted == 0 else 100.0 * killed / counted), counted


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("stats", nargs="?", type=Path, default=DEFAULT_STATS)
    parser.add_argument("--min", type=float, default=DEFAULT_MIN)
    args = parser.parse_args(argv)
    if not args.stats.exists():
        print(f"mutation stats not found: {args.stats}")  # noqa: T201
        return 1
    stats = json.loads(args.stats.read_text(encoding="utf-8"))
    pct, counted = score(stats)
    if counted == 0:
        print("no mutants were generated: check [tool.mutmut] paths")  # noqa: T201
        return 1
    ok = pct >= args.min
    print(f"mutation score {pct:.1f}% over {counted} mutants (min {args.min:.0f}%)")  # noqa: T201
    return 0 if ok else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
