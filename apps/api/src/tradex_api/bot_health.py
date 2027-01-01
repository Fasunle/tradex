"""Health per bot and per market for the analytics page (spec 012 D2).

A bot's daily P&L is the change in (cumulative realized P&L from fills + unrealized P&L from its
daily mark). Its daily return is that P&L over the previous day's allocation, so moving money in
or out of a bot is not mistaken for performance. Those returns go to :func:`drift.judge` against
its strategy's latest walk-forward (``walkforward:<strategy>``, written by ``pnpm walkforward``).

Money is ``Decimal`` until the division; the statistics are floats (ADR 0002) and come back as
6-place ``Decimal`` strings. A status only *suggests* an action: nothing here changes a bot.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Final

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from tradex_api import drift, queries
from tradex_api.drift import Backtest, Status
from tradex_api.schemas import BotHealthOut, MarketHealthOut, PortfolioHealthOut
from tradex_api.trades import Realization, realizations
from tradex_db.bot_marks_store import BotMark, SqlBotMarkStore
from tradex_db.models import Bot
from tradex_db.snapshot_store import Snapshot, SqlSnapshotStore

WALKFORWARD_PREFIX: Final = "walkforward:"  # tradex_engine.validation_job
SIX: Final = Decimal("0.000001")
ZERO: Final = Decimal(0)
_SEVERITY: Final = {Status.GREEN: 0, Status.YELLOW: 1, Status.RED: 2}


def stat(v: float | None) -> Decimal | None:
    """A statistic as a 6-place Decimal; None when missing or not finite."""
    if v is None or not math.isfinite(v):
        return None
    return Decimal(repr(float(v))).quantize(SIX)


@dataclass(frozen=True, slots=True)
class DayPnl:
    """A bot's P&L for one marked day and the allocation it was earned on (the day before's)."""

    day: date
    pnl: Decimal
    allocation: Decimal


def daily_pnl(marks: Sequence[BotMark], realized: Iterable[Realization]) -> list[DayPnl]:
    """One entry per mark after the first (marks in day order, one bot).

    An unknown unrealized P&L keeps the last known one (zero before any).
    """
    by_day: dict[date, Decimal] = defaultdict(lambda: ZERO)
    for r in realized:
        by_day[r.fill.at.date()] += r.pnl
    out: list[DayPnl] = []
    cum_realized, unrealized = ZERO, ZERO
    days = sorted(by_day)
    i = 0
    prev_total: Decimal | None = None
    prev_allocation = ZERO
    for m in marks:
        while i < len(days) and days[i] <= m.day:
            cum_realized += by_day[days[i]]
            i += 1
        if m.unrealized_pnl is not None:
            unrealized = m.unrealized_pnl
        total = cum_realized + unrealized
        if prev_total is not None:
            out.append(DayPnl(m.day, total - prev_total, prev_allocation))
        prev_total, prev_allocation = total, m.allocation
    return out


def daily_returns(marks: Sequence[BotMark], realized: Iterable[Realization]) -> list[float]:
    """Each day's P&L over the previous day's allocation; a day after a zero allocation has no
    return, as there was nothing at risk to measure it against."""
    return [float(d.pnl / d.allocation) for d in daily_pnl(marks, realized) if d.allocation > 0]


def backtest_of(payload: Mapping[str, Any] | None) -> Backtest | None:
    """The walk-forward snapshot's returns and calendar, or None if it isn't usable."""
    if not payload:
        return None
    returns, ppy = payload.get("returns"), payload.get("periods_per_year")
    if not isinstance(returns, list) or not isinstance(ppy, int) or isinstance(ppy, bool):
        return None
    if ppy < 1 or not all(_is_number(r) for r in returns):
        return None
    return Backtest([float(r) for r in returns], ppy)


def _is_number(v: object) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool)


def worst(statuses: Iterable[Status]) -> Status:
    """The worst known status; unknown only when nothing is known."""
    known = [s for s in statuses if s is not Status.UNKNOWN]
    return max(known, key=_SEVERITY.__getitem__) if known else Status.UNKNOWN


def _bot_health(
    row: Bot, marks: Sequence[BotMark], realized: Sequence[Realization], wf: Snapshot | None
) -> BotHealthOut:
    v = drift.judge(
        daily_returns(marks, realized), backtest_of(wf.payload if wf else None), row.strategy
    )
    b = v.bands
    return BotHealthOut(
        bot_id=row.name,
        strategy=row.strategy,
        asset_class=row.asset_class.value,
        status=v.status.value,
        action=v.action,
        reason=v.reason,
        days=v.days,
        live_return=stat(v.live_return) if v.days else None,
        live_drawdown=stat(v.live_drawdown) if v.days else None,
        z=stat(v.z),
        p2_5=stat(b.p2_5) if b else None,
        p10=stat(b.p10) if b else None,
        p50=stat(b.p50) if b else None,
        p95_max_drawdown=stat(b.p95_max_drawdown) if b else None,
        backtest_ran_at=wf.updated_at if wf else None,
    )


def _dec(value: object) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def histories(db: Engine) -> tuple[dict[str, list[BotMark]], dict[str, list[Realization]]]:
    """Daily marks and realized exits per bot id, deleted bots included; missing ids are empty."""
    marks: dict[str, list[BotMark]] = defaultdict(list)
    for m in SqlBotMarkStore(db).marks():
        marks[m.bot_id].append(m)
    realized: dict[str, list[Realization]] = defaultdict(list)
    for r in realizations(queries.all_fills(db)):
        realized[r.fill.bot_id].append(r)
    return marks, realized


def walkforwards(snapshots: SqlSnapshotStore) -> dict[str, Snapshot]:
    """The latest walk-forward per strategy."""
    return {
        s.key.removeprefix(WALKFORWARD_PREFIX): s for s in snapshots.with_prefix(WALKFORWARD_PREFIX)
    }


def health(db: Engine, snapshots: SqlSnapshotStore, state: Snapshot | None) -> PortfolioHealthOut:
    """Every bot's status, the worst per market, and the portfolio against your limits."""
    marks, realized = histories(db)
    backtests = walkforwards(snapshots)
    with Session(db) as session:
        rows = list(session.scalars(queries.current_bots()))
    bots = [
        _bot_health(r, marks[r.name], realized[r.name], backtests.get(r.strategy)) for r in rows
    ]
    by_market: dict[str, list[BotHealthOut]] = defaultdict(list)
    for h in bots:
        by_market[h.asset_class].append(h)
    markets = [
        MarketHealthOut(
            asset_class=m,
            status=worst(Status(h.status) for h in hs).value,
            bots=len(hs),
        )
        for m, hs in sorted(by_market.items())
    ]
    p = state.payload if state else {}
    equity, peak, day_start = (
        _dec(p.get(k)) for k in ("equity", "peak_equity", "day_start_equity")
    )
    limits = p.get("limits") or {}
    daily_loss = _dec(limits.get("daily_loss"))
    return PortfolioHealthOut(
        as_of=state.updated_at if state else None,
        bots=bots,
        markets=markets,
        current_drawdown=(max(ZERO, 1 - equity / peak) if equity is not None and peak else None),
        cut_drawdown=_dec(limits.get("cut_drawdown")),
        kill_drawdown=_dec(limits.get("kill_drawdown")),
        daily_pnl=equity - day_start if equity is not None and day_start is not None else None,
        daily_loss_limit=(
            daily_loss * day_start if daily_loss is not None and day_start is not None else None
        ),
    )


__all__ = [
    "DayPnl",
    "backtest_of",
    "daily_pnl",
    "daily_returns",
    "health",
    "histories",
    "stat",
    "walkforwards",
    "worst",
]
