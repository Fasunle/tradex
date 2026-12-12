"""Per-bot daily marks (spec 012 D2), written by the engine's ``publish_state``.

One row per bot and UTC day; each publish overwrites the day's row, so it ends up holding the
day's last mark. An unknown price (``unrealized_pnl=None``) keeps the day's last known value
rather than erasing it. Realized P&L isn't here: the API derives it from fills.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from tradex_db.models import BotDailyMarkRow


@dataclass(frozen=True, slots=True)
class BotMark:
    bot_id: str
    day: date
    allocation: Decimal
    unrealized_pnl: Decimal | None
    marked_at: datetime


class SqlBotMarkStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def record(
        self, at: datetime, bot_id: str, *, allocation: Decimal, unrealized_pnl: Decimal | None
    ) -> None:
        """Upsert the bot's mark for ``at``'s UTC day; a publish older than the stored one is
        ignored."""
        with Session(self._engine) as session, session.begin():
            row = session.get(BotDailyMarkRow, (bot_id, at.date()))
            if row is None:
                session.add(
                    BotDailyMarkRow(
                        bot_id=bot_id,
                        day=at.date(),
                        allocation=allocation,
                        unrealized_pnl=unrealized_pnl,
                        marked_at=at,
                    )
                )
                return
            if at < row.marked_at:
                return
            row.allocation = allocation
            row.marked_at = at
            if unrealized_pnl is not None:
                row.unrealized_pnl = unrealized_pnl

    def marks(self, bot_id: str | None = None, since: date | None = None) -> list[BotMark]:
        """Marks ordered by bot, then day."""
        query = select(BotDailyMarkRow).order_by(BotDailyMarkRow.bot_id, BotDailyMarkRow.day)
        if bot_id is not None:
            query = query.where(BotDailyMarkRow.bot_id == bot_id)
        if since is not None:
            query = query.where(BotDailyMarkRow.day >= since)
        with Session(self._engine) as session:
            return [
                BotMark(r.bot_id, r.day, r.allocation, r.unrealized_pnl, r.marked_at)
                for r in session.scalars(query)
            ]
