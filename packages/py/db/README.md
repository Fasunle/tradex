# tradex-db

PostgreSQL 16 + TimescaleDB via SQLAlchemy 2 and Alembic.

```
src/tradex_db/
├─ base.py          declarative base, naming conventions, MONEY/QUANTITY = NUMERIC(28,10)
├─ models.py        foundation tables: instruments, bots, capital_ledger, audit_log
├─ session.py       engine/session factory from settings, ping()
└─ migrations/      Alembic (versions/0001_foundation.py)
alembic.ini         URL comes from TRADEX_DATABASE_URL, never from this file
```

- Money and quantities are **never floats** (a unit test scans every column).
- `capital_ledger` is **append-only**: a database trigger blocks UPDATE, DELETE and TRUNCATE.
- Tables are added by the feature that owns them, each with its own migration.

```bash
pnpm db:migrate                      # upgrade to head
uv run pytest -m integration         # migration up/down, append-only trigger, model/migration drift
```
