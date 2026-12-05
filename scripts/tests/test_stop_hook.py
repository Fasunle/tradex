import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "stop_hook", Path(__file__).parent.parent / "hooks" / "stop_require_green.py"
)
assert _spec
assert _spec.loader
hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook)


def _names(files: list[str]) -> list[str]:
    return [name for name, _ in hook.suites(files)]


def test_no_changes_runs_nothing() -> None:
    assert _names([]) == []
    assert _names(["ai-docs/README.md"]) == []


def test_python_changes_run_python_suites() -> None:
    assert _names(["packages/py/core/src/tradex_core/money.py"]) == [
        "python tests",
        "python coverage gates",
    ]


def test_web_changes_run_typescript_suites() -> None:
    assert _names(["apps/web/src/app/page.tsx"]) == ["typescript types", "typescript tests"]
    assert _names(["pnpm-lock.yaml"]) == ["typescript types", "typescript tests"]


def test_json_outside_ts_dirs_does_not_trigger_typescript() -> None:
    assert _names(["coverage.json"]) == []


def test_mixed_changes_run_both() -> None:
    assert len(_names(["pyproject.toml", "packages/ts/api-client/src/index.ts"])) == 4
