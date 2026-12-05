"""``SqlBarStore``: bar persistence for the ingestor (spec 002).

Implements ``tradex_data.ingest.BarStore`` structurally (the packages don't import each other).
Upserts are idempotent: re-ingesting the same bars changes nothing, re-adjusted bars overwrite.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, Engine, func, insert, select, update
from sqlalchemy.dialects import postgresql, sqlite

from tradex_core.market import Bar, InstrumentRef, InstrumentSpec, Timeframe
from tradex_db.models import Instrument, PriceBar

_DialectInsert = Callable[[type[PriceBar]], postgresql.Insert | sqlite.Insert]
_INSERTS: dict[str, _DialectInsert] = {"postgresql": postgresql.insert, "sqlite": sqlite.insert}
_CHUNK = 1000  # rows per statement, well under both drivers' parameter limits


class UnknownInstrumentError(LookupError):
    """``ensure_instrument`` was never called for this instrument."""


class SqlBarStore:
    def __init__(self, engine: Engine) -> None:
        if engine.dialect.name not in _INSERTS:
            raise ValueError(f"unsupported database dialect: {engine.dialect.name}")
        self._engine = engine
        self._insert = _INSERTS[engine.dialect.name]
        self._ids: dict[InstrumentRef, int] = {}

    def ensure_instrument(self, ref: InstrumentRef, spec: InstrumentSpec | None) -> None:
        """Create the instrument row, or refresh its trading rules if the venue changed them.

        ``spec=None`` (rules unknown) creates the row without rules and never erases stored ones.
        """
        values: dict[str, object] = {}
        if spec is not None:
            values = {
                "quote_currency": spec.quote_currency,
                "tick_size": spec.tick_size,
                "lot_step": spec.lot_step,
                "min_notional": spec.min_notional,
                "min_qty": spec.min_qty,
            }
        with self._engine.begin() as conn:
            row = conn.execute(
                select(Instrument.id).where(
                    Instrument.venue == ref.venue, Instrument.symbol == ref.symbol
                )
            ).scalar_one_or_none()
            if row is None:
                stmt = insert(Instrument).values(
                    symbol=ref.symbol,
                    venue=ref.venue,
                    asset_class=ref.asset_class,
                    is_active=True,
                    **({"quote_currency": _quote(ref)} | values),
                )
                row = conn.execute(stmt).inserted_primary_key[0]  # type: ignore[index]
            elif values:
                conn.execute(update(Instrument).where(Instrument.id == row).values(**values))
        self._ids[ref] = int(row)

    def list_instruments(self) -> list[InstrumentRef]:
        """Every registered instrument (and remember their ids for reads)."""
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(Instrument.id, Instrument.symbol, Instrument.venue, Instrument.asset_class)
            ).all()
        refs = []
        for row in rows:
            ref = InstrumentRef(row.symbol, row.venue, row.asset_class)
            self._ids[ref] = int(row.id)
            refs.append(ref)
        return sorted(refs, key=str)

    def instrument_spec(self, ref: InstrumentRef) -> InstrumentSpec | None:
        """Stored trading rules, or None while unknown (then the instrument is not tradable)."""
        with self._engine.connect() as conn:
            row = conn.execute(select(Instrument).where(Instrument.id == self._id(ref))).one()
        if row.tick_size is None or row.lot_step is None:
            return None
        return InstrumentSpec(
            ref, row.quote_currency, row.tick_size, row.lot_step, row.min_notional, row.min_qty
        )

    def latest_ts(self, ref: InstrumentRef, timeframe: Timeframe) -> datetime | None:
        stmt = select(func.max(PriceBar.ts)).where(*self._key(ref, timeframe))
        with self._engine.connect() as conn:
            latest: datetime | None = conn.execute(stmt).scalar_one_or_none()
        return latest  # max() keeps the UtcDateTime column type, so this is aware UTC

    def read_bars(
        self, ref: InstrumentRef, timeframe: Timeframe, start: datetime, end: datetime
    ) -> list[Bar]:
        stmt = (
            select(PriceBar)
            .where(*self._key(ref, timeframe), PriceBar.ts >= start, PriceBar.ts < end)
            .order_by(PriceBar.ts)
        )
        with self._engine.connect() as conn:
            rows = conn.execute(stmt).all()
        return [Bar(r.ts, r.open, r.high, r.low, r.close, r.volume) for r in rows]

    def upsert_bars(self, ref: InstrumentRef, timeframe: Timeframe, bars: list[Bar]) -> int:
        if not bars:
            return 0
        instrument_id = self._id(ref)
        rows = [
            {
                "instrument_id": instrument_id,
                "timeframe": timeframe.value,
                "ts": b.ts,
                "open": b.open,
                "high": b.high,
                "low": b.low,
                "close": b.close,
                "volume": b.volume,
            }
            for b in bars
        ]
        with self._engine.begin() as conn:
            for chunk in _chunks(rows):
                stmt = self._insert(PriceBar).values(chunk)
                stmt = stmt.on_conflict_do_update(
                    index_elements=["instrument_id", "timeframe", "ts"],
                    set_={c: stmt.excluded[c] for c in ("open", "high", "low", "close", "volume")},
                )
                conn.execute(stmt)
        return len(rows)

    def _id(self, ref: InstrumentRef) -> int:
        try:
            return self._ids[ref]
        except KeyError:
            raise UnknownInstrumentError(f"call ensure_instrument() first for {ref}") from None

    def _key(
        self, ref: InstrumentRef, timeframe: Timeframe
    ) -> tuple[ColumnElement[bool], ColumnElement[bool]]:
        return (PriceBar.instrument_id == self._id(ref), PriceBar.timeframe == timeframe.value)


def _quote(ref: InstrumentRef) -> str:
    """Quote currency before the venue confirmed it: the part after '/' (BTC/USD), else USD."""
    _, _, quote = ref.symbol.partition("/")
    return quote or "USD"


def _chunks(rows: list[dict[str, Any]]) -> Iterator[list[dict[str, Any]]]:
    for i in range(0, len(rows), _CHUNK):
        yield rows[i : i + _CHUNK]
