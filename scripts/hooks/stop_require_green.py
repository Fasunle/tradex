"""Claude Code Stop hook: work can't be finished while tests fail (ai-docs/10, CLAUDE.md).

If any Python/config file changed (git status), run the full test suite with the
coverage gates. On failure exit 2: Claude is blocked from stopping and sees the output.
If the hook already blocked once this turn (stop_hook_active), it doesn't block again
(to avoid an endless loop) but warns the user loudly instead.
"""

import json
import subprocess
import sys

WATCHED = (".py", ".toml", ".ini", ".mako")


def changed_files() -> list[str]:
    res = subprocess.run(
        ["git", "status", "--porcelain"],  # noqa: S607
        check=False,
        capture_output=True,
        text=True,
    )
    return [
        line[3:].strip() for line in res.stdout.splitlines() if line[3:].strip().endswith(WATCHED)
    ]


def run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, check=False, capture_output=True, text=True)  # noqa: S603


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        payload = {}
    if not changed_files():
        return 0
    tests = run(
        ["uv", "run", "pytest", "--cov", "--cov-report=json", "-q", "-p", "no:cacheprovider"]
    )
    gate = (
        run(["uv", "run", "python", "scripts/check_coverage.py"]) if tests.returncode == 0 else None
    )
    if tests.returncode == 0 and gate is not None and gate.returncode == 0:
        return 0
    failed = gate if tests.returncode == 0 and gate is not None else tests
    detail = (failed.stdout + failed.stderr)[-4000:]
    if payload.get("stop_hook_active"):
        print(json.dumps({"systemMessage": "WARNING: tests or coverage gates are still failing."}))  # noqa: T201
        return 0
    sys.stderr.write(
        "Tests or coverage gates are failing. Fix them before finishing "
        "(CLAUDE.md: all tests must always pass).\n\n" + detail
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
