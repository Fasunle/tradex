"""Claude Code Stop hook: work can't be finished while tests fail (ai-docs/10, CLAUDE.md).

Looks at changed files (git status) and runs the matching suites:
- Python/config changes  -> pytest with coverage + per-path coverage gate
- TypeScript/web changes -> TS typecheck + Vitest with coverage (Turborepo)
On failure exit 2: Claude is blocked from stopping and sees the output.
If the hook already blocked once this turn (stop_hook_active), it doesn't block again
(to avoid an endless loop) but warns the user loudly instead.
"""

import json
import os
import shutil
import subprocess
import sys

PY_EXT = (".py", ".toml", ".ini", ".mako")
TS_EXT = (".ts", ".tsx", ".mts", ".mjs", ".css", ".json")


def changed_files() -> list[str]:
    res = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all"],  # noqa: S607
        check=False,
        capture_output=True,
        text=True,
    )
    return [line[3:].strip().strip('"') for line in res.stdout.splitlines() if line[3:].strip()]


def needs_python(files: list[str]) -> bool:
    return any(f.endswith(PY_EXT) for f in files)


def needs_typescript(files: list[str]) -> bool:
    ts_dirs = ("apps/web/", "packages/ts/")
    root_files = {"package.json", "pnpm-lock.yaml", "pnpm-workspace.yaml", "turbo.json"}
    return any(f.startswith(ts_dirs) and f.endswith(TS_EXT) for f in files) or any(
        f in root_files for f in files
    )


def run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    env = os.environ | {"COREPACK_ENABLE_DOWNLOAD_PROMPT": "0", "TURBO_TELEMETRY_DISABLED": "1"}
    return subprocess.run(cmd, check=False, capture_output=True, text=True, env=env)  # noqa: S603


def suites(files: list[str]) -> list[tuple[str, list[str]]]:
    plan: list[tuple[str, list[str]]] = []
    if needs_python(files):
        plan.append(("python tests", ["uv", "run", "pytest", "--cov", "--cov-report=json", "-q"]))
        plan.append(("python coverage gates", ["uv", "run", "python", "scripts/check_coverage.py"]))
    if needs_typescript(files):
        pnpm = [shutil.which("corepack") or "corepack", "pnpm"]
        plan.append(("typescript types", [*pnpm, "typecheck:ts"]))
        plan.append(("typescript tests", [*pnpm, "test:ts"]))
    return plan


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        payload = {}
    for name, cmd in suites(changed_files()):
        res = run(cmd)
        if res.returncode == 0:
            continue
        if payload.get("stop_hook_active"):
            print(json.dumps({"systemMessage": f"WARNING: {name} are still failing."}))  # noqa: T201
            return 0
        sys.stderr.write(
            f"{name} failing. Fix before finishing (CLAUDE.md: all tests must always pass).\n\n"
            + (res.stdout + res.stderr)[-4000:]
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
