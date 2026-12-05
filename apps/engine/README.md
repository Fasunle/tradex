# tradex-engine

The engine app: jobs and the `tradex-engine` CLI. It wires the data layer (`tradex-data`) to storage (`tradex-db`). Strategies, the risk gate and execution plug in here on later days.

## Commands

```bash
# Backfill/update daily bars for the whole universe (packaged universe.yaml)
pnpm backfill

# Options
pnpm backfill --timeframe 1h --since 2024-01-01
pnpm backfill --symbols BTC/USD ETH/USD
pnpm backfill --universe path/to/universe.yaml
```

`pnpm backfill` runs `uv run python -m tradex_engine.cli backfill`. The installed `tradex-engine` command does the same, but some Windows Application Control policies block the generated `.exe` launcher.

- The first run downloads from `--since` (default 2018-01-01). Later runs are incremental, with a 5-bar overlap. If the vendor re-adjusted history (a split or dividend), the full history for that instrument is downloaded again.
- Data QA runs before storage. Bad bars are rejected and listed in the report.
- Exit code 0 means every instrument succeeded, 1 means at least one failed (the others are still stored), 2 means bad arguments.
- Stocks need Alpaca keys (`TRADEX_ALPACA_API_KEY_ID` / `TRADEX_ALPACA_API_SECRET_KEY`, paper keys are fine). Without them each stock fails in the report with a clear message. Crypto bars (Alpaca) need no keys; without keys the report shows a `no_trading_rules` warning and the instrument stays untradable.
- The database comes from `TRADEX_DATABASE_URL` (run `pnpm dev:infra` and `pnpm db:migrate` first).

## Layout

| File | Purpose |
|---|---|
| `src/tradex_engine/cli.py` | Argument parsing and wiring (settings → providers → ingestor → store) |
| `src/tradex_engine/backfill.py` | Provider construction per venue, report formatting |
| `tests/` | CLI wiring tests with fake providers on in-memory SQLite |
