import json
from pathlib import Path

from tradex_api.openapi_export import build_schema, main


def test_schema_contains_health_endpoints() -> None:
    schema = build_schema()
    assert schema["info"]["title"] == "Tradex API"
    assert {"/health", "/ready"} <= set(schema["paths"])


def test_main_writes_sorted_json(tmp_path: Path) -> None:
    out = tmp_path / "nested" / "openapi.json"
    assert main(["prog", str(out)]) == 0
    written = json.loads(out.read_text(encoding="utf-8"))
    assert written == build_schema()
    assert out.read_text(encoding="utf-8").endswith("\n")


def test_main_usage_error() -> None:
    assert main(["prog"]) == 2
