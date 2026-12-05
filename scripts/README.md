# scripts

Repository tooling (Python). Not shipped in any app.

| File | Purpose |
|---|---|
| `check_coverage.py` | Per-path coverage gate: ≥ 80% per package, ≥ 95% for money paths (config in root `pyproject.toml`) |
| `hooks/post_edit_format.py` | Claude Code hook: ruff format + fix after each edit |
| `hooks/stop_require_green.py` | Claude Code hook: blocks finishing a task while tests or coverage gates fail |
| `tests/` | Tests for the above |
