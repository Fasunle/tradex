"""Equity history for the dashboard (spec 011 D4), written by the engine's ``publish_state``.

At most one point per 5 minutes, and the first call of each UTC day always writes. Intraday
points older than 30 days are pruned; the last point of each day (its close) is kept forever,
so the long-range chart and drawdown never lose a day.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Final

from sqlalchemy import Engine, delete, select
from sqlalchemy.orm import Session

from tradex_db.models import EquityPointRow

MIN_SPACING: Final = timedelta(minutes=5)
INTRADAY_KEEP: Final = timedelta(days=30)


@dataclass(frozen=True, slots=True)
class EquityPoint:
    at: datetime
    equity: Decimal
    cash: Decimal
    trading_capital: Decimal


class SqlEquityStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def record(
        self, at: datetime, *, equity: Decimal, cash: Decimal, trading_capital: Decimal
    ) -> bool:
        """Store a point unless the last one is under 5 minutes old (same day). True if stored."""
        with Session(self._engine) as session, session.begin():
            last = session.scalars(
                select(EquityPointRow.at).order_by(EquityPointRow.at.desc()).limit(1)
            ).first()
            if last is not None and (
                at <= last or (at - last < MIN_SPACING and at.date() == last.date())
            ):
                return False
            session.add(
                EquityPointRow(at=at, equity=equity, cash=cash, trading_capital=trading_capital)
            )
            if last is not None and at.date() != last.date():
                _prune(session, at - INTRADAY_KEEP)
        return True

    def points(self, since: datetime | None = None) -> list[EquityPoint]:
        query = select(EquityPointRow).order_by(EquityPointRow.at)
        if since is not None:
            query = query.where(EquityPointRow.at >= since)
        with Session(self._engine) as session:
            return [
                EquityPoint(r.at, r.equity, r.cash, r.trading_capital)
                for r in session.scalars(query)
            ]


def _prune(session: Session, cutoff: datetime) -> None:
    """Delete points before ``cutoff`` except the last one of each UTC day."""
    old = session.scalars(select(EquityPointRow.at).where(EquityPointRow.at < cutoff)).all()
    closes: dict[date, datetime] = {}
    for at in old:
        closes[at.date()] = max(at, closes.get(at.date(), at))
    drop = [at for at in old if closes[at.date()] != at]
    if drop:
        session.execute(delete(EquityPointRow).where(EquityPointRow.at.in_(drop)))
