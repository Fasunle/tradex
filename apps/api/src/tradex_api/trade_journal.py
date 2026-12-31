"""Every trade and missed buy, with why and in what market (spec 019).

Joins the engine's decisions (``trade_decisions``) with proposals, orders and fills. Profit comes
from :mod:`tradex_api.trades`, the walk every other page uses. Test trades are left out.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Final, Literal

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from tradex_api import queries
from tradex_api.exports import number, text, to_csv, when
from tradex_api.schemas import FactComparisonOut, JournalOut, JournalTradeOut, MissedTradeOut
from tradex_api.trades import ClosedTrade, closed_trades
from tradex_db.models import OrderRow, ProposalRow, TradeDecisionRow
from tradex_db.paper_test import TEST_BOT

MIN_EACH: Final = 10  # wins, and losses, before their averages are compared
SIX: Final = Decimal("0.000001")
TWO: Final = Decimal("0.01")
Result = Literal["won", "lost", "even"]


@dataclass(frozen=True, slots=True)
class _Links:
    """How decisions, proposals and orders find each other."""

    entries: dict[tuple[str, str, datetime], OrderRow]  # bot, symbol, first fill
    orders: dict[str, OrderRow]  # by client order id
    by_reservation: dict[str, OrderRow]
    decisions: dict[str, TradeDecisionRow]  # by reservation (buys) or client order id (sells)
    proposals: dict[str, ProposalRow]


def _result(pnl: Decimal) -> Result:
    if pnl == 0:
        return "even"
    return "won" if pnl > 0 else "lost"


def _exit_reason(order: OrderRow | None, decision: TradeDecisionRow | None) -> str:
    if order is not None and order.role == "stop":
        return "stop loss"
    if decision is not None:
        return decision.reason
    return "closed by you or by a loss limit"


def _trade(t: ClosedTrade, links: _Links) -> JournalTradeOut:
    entry = links.entries.get((t.bot_id, t.symbol, t.opened_at)) if t.opened_at else None
    why = links.decisions.get(entry.reservation_id or "") if entry is not None else None
    cost = t.quantity * t.average_cost
    stop = entry.attach_stop if entry is not None else None
    planned_loss = t.quantity * (t.average_cost - stop) if stop is not None else Decimal(0)
    held = t.closed_at - t.opened_at if t.opened_at is not None else None
    return JournalTradeOut(
        bot_id=t.bot_id,
        strategy=why.strategy if why is not None else None,
        symbol=t.symbol,
        result=_result(t.pnl),
        opened_at=t.opened_at,
        closed_at=t.closed_at,
        quantity=t.quantity,
        average_cost=t.average_cost,
        exit_price=t.exit_price,
        pnl=t.pnl,
        pnl_pct=(t.pnl / cost).quantize(SIX) if cost > 0 else None,
        r_multiple=(t.pnl / planned_loss).quantize(TWO) if planned_loss > 0 else None,
        hold_hours=(
            (Decimal(held.total_seconds()) / 3600).quantize(TWO) if held is not None else None
        ),
        entry_reason=why.reason if why is not None else None,
        exit_reason=_exit_reason(
            links.orders.get(t.exit_order_id), links.decisions.get(t.exit_order_id)
        ),
        params=why.params if why is not None else {},
        regime=why.regime if why is not None else None,
        facts=why.facts if why is not None else {},
    )


def _missed(d: TradeDecisionRow, links: _Links) -> MissedTradeOut | None:
    """The buy that didn't happen, with its final state; None if it did (even partly)."""
    outcome, detail = d.outcome, d.detail
    order = links.by_reservation.get(d.reservation_id or "")
    proposal = links.proposals.get(d.reservation_id or "")
    if order is not None:
        if order.filled_quantity > 0:
            return None
        outcome, detail = order.status, order.detail or "the order was not filled"
    elif proposal is not None:
        outcome, detail = proposal.status, proposal.detail or detail
    return MissedTradeOut(
        at=d.at,
        bot_id=d.bot_id,
        strategy=d.strategy,
        symbol=d.symbol,
        price=d.price,
        reason=d.reason,
        outcome=outcome,
        detail=detail,
        params=d.params,
        regime=d.regime,
        facts=d.facts,
    )


def load(db: Engine, bot: str | None = None) -> tuple[list[JournalTradeOut], list[MissedTradeOut]]:
    """All closed trades and all missed buys, newest first."""
    with Session(db) as session:
        decisions = list(session.scalars(select(TradeDecisionRow).order_by(TradeDecisionRow.id)))
        orders = {o.client_order_id: o for o in session.scalars(select(OrderRow))}
        proposals = {p.id: p for p in session.scalars(select(ProposalRow))}
    fills = queries.all_fills(db)
    links = _Links(
        entries={
            (f.bot_id, f.symbol, f.at): orders[f.client_order_id] for f in fills if f.side == "buy"
        },
        orders=orders,
        by_reservation={o.reservation_id: o for o in orders.values() if o.reservation_id},
        decisions={k: d for d in decisions if (k := _key(d))},
        proposals=proposals,
    )

    def wanted(bot_id: str) -> bool:
        return bot_id != TEST_BOT and (bot is None or bot_id == bot)

    trades = [
        _trade(t, links)
        for t in closed_trades(fills, queries.trading_rules(db))
        if wanted(t.bot_id)
    ]
    buys = (d for d in decisions if d.intent == "entry" and wanted(d.bot_id))
    missed = [m for d in buys if (m := _missed(d, links)) is not None]
    return trades[::-1], missed[::-1]


def _key(d: TradeDecisionRow) -> str | None:
    return d.reservation_id if d.intent == "entry" else d.client_order_id


def _averages(trades: Sequence[JournalTradeOut], result: Result) -> dict[str, float]:
    """Average of each fact over the trades with that result, where at least MIN_EACH have it."""
    values: dict[str, list[float]] = {}
    for t in trades:
        if t.result == result:
            for name, v in t.facts.items():
                if v is not None:
                    values.setdefault(name, []).append(v)
    return {k: round(sum(v) / len(v), 6) for k, v in values.items() if len(v) >= MIN_EACH}


def compare(trades: Sequence[JournalTradeOut]) -> list[FactComparisonOut]:
    """Average market conditions of winners against losers. A hint for review, not a proof."""
    won, lost = _averages(trades, "won"), _averages(trades, "lost")
    return [FactComparisonOut(fact=k, won=won[k], lost=lost[k]) for k in sorted(won) if k in lost]


def build(db: Engine, *, bot: str | None, result: Result | None, limit: int) -> JournalOut:
    """The journal page. Totals and the comparison cover every trade; the lists are cut."""
    trades, missed = load(db, bot)
    results = [t.result for t in trades]
    shown = [t for t in trades if result is None or t.result == result]
    return JournalOut(
        won=results.count("won"),
        lost=results.count("lost"),
        even=results.count("even"),
        pnl=sum((t.pnl for t in trades), Decimal(0)),
        missed_total=len(missed),
        trades=shown[:limit],
        missed=missed[:limit],
        comparison=compare(trades),
        comparison_needs=MIN_EACH,
    )


_COLUMNS: Final = (
    "result",
    "at",
    "closed_at",
    "bot_id",
    "strategy",
    "symbol",
    "price",
    "pnl",
    "pnl_pct",
    "r_multiple",
    "hold_hours",
    "entry_reason",
    "outcome",
    "regime",
)
type _Row = JournalTradeOut | MissedTradeOut


def _optional(v: Decimal | None) -> str:
    return "" if v is None else number(v)


def _cells(r: _Row) -> list[str]:
    """The fixed columns, in the order of ``_COLUMNS``."""
    opened: datetime | None
    closed: datetime | None
    reason: str | None = r.reason if isinstance(r, MissedTradeOut) else r.entry_reason
    if isinstance(r, MissedTradeOut):
        opened, closed, price = r.at, None, r.price
        label, outcome = "missed", f"{r.outcome}: {r.detail}"
        numbers = [""] * 4
    else:
        opened, closed, price = r.opened_at, r.closed_at, r.average_cost
        label, outcome = r.result, r.exit_reason
        numbers = [_optional(v) for v in (r.pnl, r.pnl_pct, r.r_multiple, r.hold_hours)]
    names = [text(v) for v in (r.bot_id, r.strategy, r.symbol)]
    why = [text(v) for v in (reason, outcome, r.regime)]
    return [label, when(opened), when(closed), *names, number(price), *numbers, *why]


def training_csv(db: Engine) -> str:
    """One row per closed trade and per missed buy, oldest first, with the market at the buy.
    ``result`` is the label: won, lost, even or missed."""
    trades, missed = load(db)
    rows: list[_Row] = [*trades, *missed]
    rows.sort(key=lambda r: r.at if isinstance(r, MissedTradeOut) else r.opened_at or r.closed_at)
    params = sorted({k for r in rows for k in r.params})
    facts = sorted({k for r in rows for k in r.facts})

    def line(r: _Row) -> list[str]:
        settings = [text(str(r.params[p])) if p in r.params else "" for p in params]
        market = ["" if (v := r.facts.get(f)) is None else repr(v) for f in facts]
        return [*_cells(r), *settings, *market]

    header = [*_COLUMNS, *(f"param_{p}" for p in params), *(f"fact_{f}" for f in facts)]
    return to_csv(header, (line(r) for r in rows))


__all__ = ["build", "compare", "load", "training_csv"]
