"""Gathers the data behind ``GET /analytics/scores`` (spec 017) and runs :mod:`tradex_api.scoring`.

A strategy is judged on every bot that ever used it, deleted ones included: closing a bad bot
must not hide its losses. Test trades have their own reserved bot id, which is in no list here.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from itertools import pairwise
from typing import Final

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from tradex_api import analytics, bot_health, queries
from tradex_api.bot_health import stat
from tradex_api.drift import Status, max_drawdown
from tradex_api.schemas import BotScoreOut, ScoreOut, ScoresOut, StrategyScoreOut
from tradex_api.scoring import BotFacts, Record, Score, advise, rate_strategy
from tradex_api.trades import ClosedTrade, closed_trades
from tradex_db.bot_marks_store import BotMark
from tradex_db.models import Bot, BotStatus
from tradex_db.snapshot_store import Snapshot, SqlSnapshotStore

_POINT: Final = Decimal("0.1")


def days_since_raise(marks: Sequence[BotMark], today: date) -> int | None:
    """Days since the bot's funding last went up, from its daily marks (in day order)."""
    raised = [b.day for a, b in pairwise(marks) if b.allocation > a.allocation]
    return (today - raised[-1]).days if raised else None


def _live(returns: Sequence[float], trades: Sequence[ClosedTrade]) -> tuple[Record, Decimal]:
    """The live record and its realized P&L."""
    stats = analytics.trade_stats(trades)
    pf = None if stats.profit_factor is None else float(stats.profit_factor)
    return Record(returns, analytics.DAYS_PER_YEAR, stats.trades, pf), stats.realized_pnl


def _backtest(snap: Snapshot | None) -> Record | None:
    """The walk-forward's out-of-sample record, or None if it isn't usable."""
    b = bot_health.backtest_of(snap.payload) if snap else None
    if snap is None or b is None:
        return None
    metrics = snap.payload.get("metrics") or {}
    trades, pf = metrics.get("trades"), metrics.get("profit_factor")
    return Record(
        b.returns,
        b.periods_per_year,
        trades if isinstance(trades, int) else 0,
        float(pf) if isinstance(pf, int | float) else None,
    )


def _score_out(s: Score | None) -> ScoreOut | None:
    if s is None:
        return None
    parts = (s.risk_return, s.drawdown, s.trade_quality, s.reliability)
    a, b, c, d = (Decimal(repr(p)).quantize(_POINT) for p in parts)
    return ScoreOut(total=s.total, risk_return=a, drawdown=b, trade_quality=c, reliability=d)


def build(
    db: Engine, snapshots: SqlSnapshotStore, state: Snapshot | None, today: date
) -> ScoresOut:
    """Scores for every current bot (best first) and every strategy known to the app."""
    with Session(db) as session:
        rows = list(session.scalars(select(Bot).order_by(Bot.name)))
    marks, realized = bot_health.histories(db)
    trades = closed_trades(queries.all_fills(db), queries.trading_rules(db))
    health = {h.bot_id: h for h in bot_health.health(db, snapshots, state).bots}

    def bot_score(b: Bot) -> BotScoreOut:
        record, pnl = _live(
            bot_health.daily_returns(marks[b.name], realized[b.name]),
            [t for t in trades if t.bot_id == b.name],
        )
        a = advise(
            BotFacts(
                record=record,
                health=Status(health[b.name].status),
                allocation=b.allocation,
                days_since_raise=days_since_raise(marks[b.name], today),
            )
        )
        days = len(record.returns)
        return BotScoreOut(
            bot_id=b.name,
            strategy=b.strategy,
            asset_class=b.asset_class.value,
            score=_score_out(a.score),
            advice=a.advice.value,
            reason=a.reason,
            allocation=b.allocation,
            suggested_allocation=a.suggested_allocation,
            days=days,
            trades=record.trades,
            realized_pnl=pnl,
            total_return=stat(record.total_return) if days else None,
            max_drawdown=stat(max_drawdown(record.returns)) if days else None,
        )

    backtests = bot_health.walkforwards(snapshots)

    def strategy_score(name: str) -> StrategyScoreOut:
        users = {b.name for b in rows if b.strategy == name}
        daily = [d for u in users for d in bot_health.daily_pnl(marks[u], realized[u])]
        live, pnl = _live(
            [r for _, r in analytics.combine(daily)], [t for t in trades if t.bot_id in users]
        )
        snap = backtests.get(name)
        r = rate_strategy(_backtest(snap), live)
        return StrategyScoreOut(
            strategy=name,
            rating=r.rating.value,
            score=r.score,
            backtest=_score_out(r.backtest),
            backtest_ran_at=snap.updated_at if snap else None,
            live=_score_out(r.live),
            bots=len(users),
            trades=live.trades,
            realized_pnl=pnl,
        )

    runnable = state.payload.get("strategies", []) if state else []
    names = {str(s) for s in runnable} | {b.strategy for b in rows} | set(backtests)
    bots = [bot_score(b) for b in rows if b.status is not BotStatus.DELETED]
    strategies = [strategy_score(n) for n in sorted(names)]
    return ScoresOut(
        bots=sorted(bots, key=lambda b: -1 if b.score is None else b.score.total, reverse=True),
        strategies=sorted(
            strategies, key=lambda s: -1 if s.score is None else s.score, reverse=True
        ),
    )


__all__ = ["build", "days_since_raise"]
