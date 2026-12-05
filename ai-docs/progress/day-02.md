# Day 2 — Data layer (2026-12-05)

Spec: [002-data-layer](../specs/002-data-layer.md) · Branch: `feat/day-02-data-layer`

## Done
- **`tradex_core.market`:** `AssetClass`, `Timeframe`, `InstrumentRef`, `InstrumentSpec`, `Bar` (Decimal only, aware UTC).
- **`tradex-data`** (new package):
  - Shared `HttpClient`: timeouts, exponential backoff on 429/5xx and network errors, typed errors, JSON floats parsed as `Decimal`.
  - **Alpaca** (US stocks): split/dividend-adjusted bars, IEX feed, pagination; news for Day 6.
  - **CCXT** (crypto, public endpoints): paginated OHLCV, exact float→Decimal conversion, instrument specs from venue precision (tick-size and decimal-places modes).
  - **FRED** observations (missing → `None`), **SEC EDGAR** (ticker → CIK, recent 10-K/10-Q/8-K, ≤ 10 req/s throttle, User-Agent from settings).
  - **Data QA**: errors (non-positive price, negative volume, inconsistent OHLC, duplicates) drop the bar; warnings (outliers, calendar-aware gaps, staleness) are reported. Property test: valid generated series never produce errors.
  - **Universe** YAML (versioned, validated): 18 US ETFs/large caps + BTC/ETH/SOL.
  - **Ingestor**: backfill, incremental with a 5-bar overlap, full refresh when the vendor re-adjusted history, only closed bars stored, failures isolated per instrument.
- **`tradex-db`:** `bars` hypertable (migration 0002), `SqlBarStore` (idempotent upsert, chunked, works on Postgres and SQLite), `ExactNumeric` / `UtcDateTime` column types. Models now use core's `AssetClass`.
- **`apps/engine`** (new): `pnpm backfill` CLI with per-instrument report and exit codes.
- Docs: package READMEs (data, engine, db), `.env.example`, CLAUDE.md, README, CHANGELOG, spec 002.

## Results
- Python unit tests: **229 passed**, coverage **100%**, per-path gates OK. Integration: **6 passed** (migrations up/down, drift check, append-only ledger, hypertable, bar store on Postgres).
- ruff, mypy strict (60 files), import-linter (5 contracts, new: api and engine stay independent): clean.

## Refactor step
- `_to_decimal` → public `tradex_core.money.to_decimal` (with docstring); market types use it.
- Removed Alpaca's redundant number helper: `Bar` already validates int/Decimal and rejects strings and floats (new test).
- Ingestor overlap check: one range read instead of two.
- `SqlBarStore.latest_ts`: dropped a manual timezone fix; `max()` keeps the column's `UtcDateTime` type.

## Bugs found by tests
- `bars` CHECK constraints compared text-stored decimals lexicographically on SQLite (`'101' >= '99'` is false). Regression test first, then the constraints were scoped to Postgres. Details in spec 002 notes.

## Findings that need you
- **Crypto exchanges are DNS-blocked on this network.** Kraken, Binance, Coinbase, Bybit, KuCoin and Luno don't resolve; Alpaca, FRED and SEC do. So the live crypto smoke test couldn't run (the failure path itself worked: clear per-instrument errors, exit code 1).
  - Recommended: use **Alpaca for v1 crypto data** (its crypto bars endpoint is reachable and needs no keys for data; it's also the paper broker). Needs Alpaca keys to load real crypto lot/tick sizes. Small follow-up.
  - Not recommended: working around the block with other DNS/VPN settings. That's your network decision, and it conflicts with the no-spoofing rule for brokers.
- **Keys for live verification:** Alpaca paper keys (stocks, and crypto specs), a FRED key, and an SEC User-Agent with your contact address. Put them in `.env` (never committed).
- On this machine, Windows Application Control blocks uv's generated `tradex-engine.exe`. `pnpm backfill` uses `python -m` instead.

## Next
- Day 3 (doc 06): quant library / indicators and the backtest engine on stored bars.
