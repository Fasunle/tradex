"""Write the API's OpenAPI schema to a file (the source for the generated TS client).

Usage: uv run python -m tradex_api.openapi_export packages/ts/api-client/openapi.json
CI regenerates it and fails if the committed copy is out of date.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from tradex_api.health import ReadinessChecks
from tradex_api.main import create_app
from tradex_core.settings import Environment, Settings


def build_schema() -> dict[str, Any]:
    """OpenAPI schema without touching any real service."""
    app = create_app(Settings(_env_file=None, environment=Environment.TEST), ReadinessChecks({}))
    return app.openapi()


def write_schema(target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(build_schema(), indent=2, sort_keys=True) + "\n"
    target.write_text(payload, encoding="utf-8", newline="\n")  # same bytes on every OS


def main(argv: list[str]) -> int:
    if len(argv) != 2:  # noqa: PLR2004
        sys.stderr.write("usage: python -m tradex_api.openapi_export <output.json>\n")
        return 2
    write_schema(Path(argv[1]))
    return 0


if __name__ == "__main__":  # pragma: no cover - thin CLI wrapper, main() is tested
    sys.exit(main(sys.argv))
