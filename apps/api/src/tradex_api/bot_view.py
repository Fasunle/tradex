"""Position context for the dashboard (spec 012): time in trade from our fills, and the research
behind each holding. Pure over fills plus one query for reports; money is ``Decimal``.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from tradex_api.schemas import FillOut, PositionOut
from tradex_api.trades import Rules, opened_at
from tradex_db.models import ResearchReportRow


def latest_reports(db: Engine, symbols: Iterable[str]) -> dict[str, str]:
    """The newest research report id per symbol."""
    out: dict[str, str] = {}
    with Session(db) as session:
        for symbol in sorted(set(symbols)):
            row = session.scalars(
                select(ResearchReportRow.id)
                .where(ResearchReportRow.symbol == symbol)
                .order_by(ResearchReportRow.as_of.desc())
                .limit(1)
            ).first()
            if row is not None:
                out[symbol] = str(row)
    return out


def with_context(
    db: Engine, held: Sequence[PositionOut], fills: Iterable[FillOut], rules: Rules
) -> list[PositionOut]:
    """Add time in trade and the research report to each position."""
    starts = opened_at(fills, rules)
    reports = latest_reports(db, (p.symbol for p in held))
    return [
        p.model_copy(
            update={
                "opened_at": starts.get((p.bot_id, p.symbol)),
                "report_id": reports.get(p.symbol),
            }
        )
        for p in held
    ]


__all__ = ["latest_reports", "opened_at", "with_context"]
