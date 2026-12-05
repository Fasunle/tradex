# 002 — Data layer: market data, macro, filings, QA, storage, backfill

Status: implemented (plan approval 2026-12-05) · Owner: Claude · Date: 2026-12-05 · Money path: no (prices feed sizing later, but nothing here sizes or sends orders)

## Goal
Day 2 of doc 06. Reliable, validated price history for the trading universe (US stocks/ETFs + crypto), stored in TimescaleDB and kept up to date incrementally, plus clients for macro data (FRED) and company filings (SEC EDGAR) that the research engine uses on Day 6. Bad data must never silently reach strategies.

## Acceptance criteria
- [x] **Domain types in `tradex_core.market`:** `AssetClass`, `Timeframe`, `InstrumentRef`, `InstrumentSpec` (tick size, lot step, min notional), `Bar` (Decimal OHLCV, UTC timestamp). Floats rejected. A `Bar` can't be built with floats or a naive timestamp; value consistency (OHLC, positive prices) is checked by data QA (see notes).
- [x] **`tradex_data` package:**
  - `BarProvider` protocol: `fetch_bars(ref, timeframe, start, end)` and `instrument_spec(ref)`.
  - **Alpaca adapter** (US stocks): daily/intraday bars, split- and dividend-adjusted (`adjustment=all`), IEX feed, pagination, JSON parsed straight to `Decimal`; news fetch for Day 6.
  - **CCXT adapter** (crypto, public endpoints, no keys): OHLCV with pagination, instrument specs from the venue's market precision.
  - **FRED client**: series observations (missing values as `None`).
  - **EDGAR client**: ticker → CIK, recent filings (10-K, 10-Q, 8-K), SEC fair-access rules (declared User-Agent, ≤ 10 requests/second).
  - Shared HTTP layer: timeouts, retry with backoff on 429/5xx, typed errors. Keys/User-Agent from settings (`SecretStr`), never logged.
  - **Data QA**: OHLC consistency, non-positive prices, negative volume, duplicate timestamps, gaps (calendar-aware: weekdays for equities, continuous for crypto), outlier moves, stale series. Errors block the bar; warnings are reported.
  - **Universe** from a versioned YAML file (liquid US ETFs + large caps, BTC/ETH/SOL).
  - **Ingestor**: backfill from a start date, then incremental updates with an overlap window. If overlapping bars changed (split/dividend re-adjustment), re-download the full history for that instrument.
- [x] **`tradex_db`:** `bars` hypertable (migration 0002; NUMERIC OHLCV, PK `(instrument_id, timeframe, ts)`), `SqlBarStore` (ensure instrument, latest timestamp, idempotent upsert, range read) that works on Postgres and in SQLite unit tests.
- [x] **`apps/engine`** (new): `tradex-engine backfill` CLI wiring universe → providers → QA → store, printing a per-instrument report.
- [x] Unit tests use recorded/mocked HTTP and a fake exchange (no network). Integration tests run against the dev database.
- [ ] A live smoke run of the crypto backfill (public data) when the network allows. **Not possible yet:** this network's DNS doesn't resolve any crypto exchange domain (see notes).
- [x] Coverage ≥ 80% everywhere (100%). All tests pass.

## Design
```
tradex_core.market  ← tradex_data (providers, QA, universe, ingestor)
                    ← tradex_db   (bars table, SqlBarStore)
                    ← apps/engine (CLI wires data + db)
```
- **Ingestor flow per instrument:** `latest = store.latest_ts()` → none: fetch from `backfill_start`. Some: fetch from `latest - overlap` (5 bars). Compare the overlap with stored bars: a changed close means re-adjusted history, so refetch from `backfill_start`. Then run QA, drop error bars, upsert the rest, return an `IngestReport` (fetched, stored, rejected, issues, full_refresh flag).
- **Decimal end to end:** Alpaca JSON is parsed with `parse_float=Decimal`. CCXT floats are converted with `Decimal(str(x))` at the boundary only.
- **Timestamps:** always timezone-aware UTC.

## Risks & security
- API keys (Alpaca, FRED) as `SecretStr`; the SEC User-Agent is configured by the user (it should contain a contact address, which stays local). Nothing is hard-coded.
- External data is untrusted: QA runs before storage, and responses are schema-checked (missing fields → typed error, not a crash later).
- Rate limits respected (EDGAR throttle, retry with backoff).

## Test plan
Unit: domain-type validation (property tests), each adapter against mocked HTTP / a fake exchange (pagination, adjustment params, errors, retries), QA rules (examples + property tests: valid generated series produce no errors), universe loading, ingestor paths (first backfill, incremental, re-adjustment refresh, QA rejection), SqlBarStore on SQLite, CLI wiring with fakes. Integration: migration 0002 creates a hypertable; SqlBarStore round-trip on Postgres.

## Docs to update
Package READMEs (data, engine), db README, `.env.example`, CLAUDE.md package list, CHANGELOG, `ai-docs/progress/day-02.md`.

## Implementation notes (2026-12-05)
- **QA owns value checks, not `Bar`.** `Bar` enforces types and UTC. OHLC consistency and positive prices are QA errors, so a single bad vendor bar is dropped and reported instead of aborting the whole fetch.
- **Only closed bars are stored** (`ts + step <= now`). Otherwise a bar that was still forming would differ on the next run and trigger a needless full refresh.
- **`bars` CHECK constraints are Postgres-only** (`ddl_if`). SQLite unit tests store decimals as text to stay exact, and text comparison is lexicographic (`'101' < '99'`); a regression test covers this. Postgres enforces the constraints and QA checks the same rules before writes.
- **Hypertable without Timescale's default `ts` index.** The primary key `(instrument_id, timeframe, ts)` serves every query, and the schema-drift test stays exact.
- **Live smoke test:** this network's DNS doesn't resolve Kraken, Binance, Coinbase, Bybit, KuCoin or Luno. Alpaca (data + paper), FRED and SEC are reachable. Alpaca's crypto bars endpoint answers without keys, which makes Alpaca a candidate for v1 crypto data (same venue as the paper broker). Adding it needs real Alpaca crypto lot/tick sizes from the trading assets API (keys required). Follow-up, not built here.

## Out of scope
Storing macro/filings/news (the research engine adds those tables on Day 6), live WebSocket streams (dashboard, Day 10–12), index-constituent universes (static list for v1), paid data vendors.
