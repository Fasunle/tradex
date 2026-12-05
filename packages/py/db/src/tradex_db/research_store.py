"""``SqlResearchStore``: research reports for the pipeline cache, the orchestrator and the
scorecard (spec 007). Stores plain values; the engine maps them to and from ``ResearchReport``."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Engine, insert, select
from sqlalchemy.orm import Session

from tradex_db.models import ResearchReportRow


@dataclass(frozen=True, slots=True)
class StoredReport:
    id: str
    symbol: str
    as_of: datetime
    model: str
    verdict: str
    conviction: int
    horizon_days: int
    entry_price: Decimal | None
    cost_usd: Decimal
    unverified_sources: int
    payload: dict[str, Any]


def _stored(row: ResearchReportRow) -> StoredReport:
    return StoredReport(
        str(row.id),
        row.symbol,
        row.as_of,
        row.model,
        row.verdict,
        row.conviction,
        row.horizon_days,
        row.entry_price,
        row.cost_usd,
        row.unverified_sources,
        dict(row.payload),
    )


class SqlResearchStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(
        self,
        *,
        symbol: str,
        as_of: datetime,
        model: str,
        verdict: str,
        conviction: int,
        horizon_days: int,
        entry_price: Decimal | None,
        cost_usd: Decimal,
        unverified_sources: int,
        payload: dict[str, Any],
    ) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                insert(ResearchReportRow).values(
                    symbol=symbol,
                    as_of=as_of,
                    model=model,
                    verdict=verdict,
                    conviction=conviction,
                    horizon_days=horizon_days,
                    entry_price=entry_price,
                    cost_usd=cost_usd,
                    unverified_sources=unverified_sources,
                    payload=payload,
                )
            )

    def latest(self, symbol: str, since: datetime) -> StoredReport | None:
        query = (
            select(ResearchReportRow)
            .where(ResearchReportRow.symbol == symbol, ResearchReportRow.as_of >= since)
            .order_by(ResearchReportRow.as_of.desc())
            .limit(1)
        )
        with Session(self._engine) as session:
            row = session.scalars(query).first()
            return None if row is None else _stored(row)

    def between(self, start: datetime, end: datetime) -> list[StoredReport]:
        query = (
            select(ResearchReportRow)
            .where(ResearchReportRow.as_of >= start, ResearchReportRow.as_of < end)
            .order_by(ResearchReportRow.as_of, ResearchReportRow.symbol)
        )
        with Session(self._engine) as session:
            return [_stored(r) for r in session.scalars(query)]
