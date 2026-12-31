# scripts

Repository tooling (Python). Not shipped in any app.

| File | Purpose |
|---|---|
| `check_coverage.py` | Per-path coverage gate: ≥ 80% per package, ≥ 95% for money paths (config in root `pyproject.toml`) |
| `run_mutation.py` | Copies the money packages into `build/mutation/` (one `src/`) and runs mutmut there; Linux only (CI) |
| `check_mutation.py` | Mutation score gate: ≥ 85% on money paths |
| `hooks/post_edit_format.py` | Claude Code hook: ruff format + fix after each edit |
| `hooks/stop_require_green.py` | Claude Code hook: blocks finishing a task while tests or coverage gates fail |
| `tests/` | Tests for the above |
