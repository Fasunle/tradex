# tradex-db

PostgreSQL 16 + TimescaleDB via SQLAlchemy 2 and Alembic.

```
src/tradex_db/
├─ base.py          declarative base, naming conventions, MONEY/QUANTITY = NUMERIC(28,10)
├─ types.py         ExactNumeric (exact on SQLite too), UtcDateTime (aware UTC only)
├─ models.py        instruments, bots, capital_ledger, audit_log, bars (PriceBar), research_reports
├─ bar_store.py     SqlBarStore: ensure instrument, latest ts, idempotent upsert, range read
├─ research_store.py SqlResearchStore: add a report, latest per symbol since, list a window
├─ session.py       engine/session factory from settings, ping()
└─ migrations/      Alembic (0001_foundation, 0002_bars, 0003_instrument_rules_optional, 0004_research_reports)
alembic.ini         URL comes from TRADEX_DATABASE_URL, never from this file
```

- Money and quantities are **never floats** (a unit test scans every column).
- `capital_ledger` is **append-only**: a database trigger blocks UPDATE, DELETE and TRUNCATE.
- Tables are added by the feature that owns them, each with its own migration.
- `instruments` trading rules (`tick_size`, `lot_step`, `min_qty`, `min_notional`) are nullable (migration 0003). NULL means unknown, so the instrument is **not tradable**: sizing and order code must refuse it.
- `bars` is a TimescaleDB hypertable on `ts` (30-day chunks), primary key `(instrument_id, timeframe, ts)`. Its CHECK constraints are created on Postgres only: SQLite unit tests store decimals as text, where comparisons would be lexicographic. Data QA enforces the same rules before every write.
- `SqlBarStore` implements `tradex_data.ingest.BarStore` structurally; the two packages never import each other (import-linter).

```bash
pnpm db:migrate                      # upgrade to head
uv run pytest -m integration         # migration up/down, append-only trigger, model/migration drift,
                                     # bars hypertable, SqlBarStore round-trip on Postgres
```
