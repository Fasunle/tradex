"""Claude Code PostToolUse hook: format + lint-fix the Python file that was just edited.

Reads the hook payload (JSON) from stdin. Never blocks: lint problems that can't be
auto-fixed are reported back to Claude as context instead.
"""

import json
import subprocess
import sys
from pathlib import Path


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0
    tool_input = payload.get("tool_input") or {}
    path = tool_input.get("file_path") or (payload.get("tool_response") or {}).get("filePath")
    if not path or not path.endswith(".py") or not Path(path).is_file():
        return 0
    subprocess.run(["uv", "run", "ruff", "format", "--quiet", path], check=False)  # noqa: S603, S607
    lint = subprocess.run(  # noqa: S603
        ["uv", "run", "ruff", "check", "--fix", "--quiet", path],  # noqa: S607
        check=False,
        capture_output=True,
        text=True,
    )
    if lint.returncode != 0 and lint.stdout.strip():
        out = {
            "hookSpecificOutput": {
                "hookEventName": "PostToolUse",
                "additionalContext": f"ruff found issues in {path}:\n{lint.stdout[-3000:]}",
            }
        }
        print(json.dumps(out))  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main())
