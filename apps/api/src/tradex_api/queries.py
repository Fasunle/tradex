"""Read models over the database (spec 010). No business logic is duplicated from the engine:
live state comes from the engine's snapshot; history comes from orders, fills and the ledger.
P&L is computed from fills with ``Decimal`` (average cost per bot and instrument).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import Engine, Select, case, exists, func, select
from sqlalchemy.orm import Session

from tradex_api.bot_view import with_context
from tradex_api.schemas import (
    BotAnalyticsOut,
    BotOut,
    BreakersOut,
    CapitalAccountOut,
    CommandOut,
    FillOut,
    LedgerEntryOut,
    LossLimitsOut,
    OrderOut,
    PortfolioOut,
    PositionOut,
    ProposalOut,
    ReportDetailOut,
    ReportOut,
    ResearchSummaryOut,
    TransferOut,
)
from tradex_api.trades import realizations
from tradex_core.market import InstrumentRef, InstrumentSpec, Timeframe
from tradex_db.bar_store import SqlBarStore
from tradex_db.commands import MAX_AGE, Command, CommandStatus
from tradex_db.models import (
    Bot,
    BotStatus,
    CapitalLedgerEntry,
    ExternalTransferRow,
    FillRow,
    Instrument,
    LedgerBucket,
    LedgerEntryType,
    OrderRow,
    ProposalRow,
    ResearchReportRow,
)
from tradex_db.snapshot_store import Snapshot
from tradex_risk.limits import LOSS_CEILINGS

ZERO = Decimal(0)
STALE_AFTER = timedelta(minutes=3)  # the engine publishes every minute
THESIS_CHARS = 300
RATIO = Decimal("0.000001")


class EngineStateMissingError(LookupError):
    """The engine hasn't published a state snapshot yet."""


def _d(value: Any) -> Decimal:
    return Decimal(str(value))


def _opt(value: Any) -> Decimal | None:
    return None if value is None else _d(value)


# ---------------------------------------------------------------- portfolio


def positions(state: dict[str, Any]) -> list[PositionOut]:
    return [
        PositionOut(
            bot_id=p["bot_id"],
            symbol=p["symbol"],
            venue=p["venue"],
            asset_class=p["asset_class"],
            quantity=_d(p["quantity"]),
            average_price=_d(p["average_price"]),
            last_price=_opt(p.get("last_price")),
            unrealized_pnl=_opt(p.get("unrealized_pnl")),
            stop=_opt(p.get("stop")),
            stop_distance=_stop_distance(_opt(p.get("last_price")), _opt(p.get("stop"))),
        )
        for p in state.get("positions", [])
    ]


def _stop_distance(last: Decimal | None, stop: Decimal | None) -> Decimal | None:
    if last is None or stop is None or last <= 0:
        return None
    return ((last - stop) / last).quantize(RATIO)


def positions_in_context(db: Engine, state: dict[str, Any]) -> list[PositionOut]:
    """Positions from the engine's state, with time in trade and research (spec 012)."""
    return with_context(db, positions(state), all_fills(db), trading_rules(db))


def realized_pnl(db: Engine) -> Decimal:
    """Realized trading P&L from the ledger: the MARKET contra account, negated."""
    with Session(db) as session:
        total = session.scalar(
            select(func.sum(CapitalLedgerEntry.amount)).where(
                CapitalLedgerEntry.bucket == LedgerBucket.MARKET
            )
        )
    return -_d(total or 0)


def portfolio(snapshot: Snapshot | None, db: Engine, now: datetime) -> PortfolioOut:
    if snapshot is None:
        raise EngineStateMissingError("the engine has not published its state yet")
    state = snapshot.payload
    held = positions_in_context(db, state)
    exposure = sum((p.quantity * (p.last_price or p.average_price) for p in held), start=ZERO)
    unrealized = sum((p.unrealized_pnl or ZERO for p in held), start=ZERO)
    breakers = state.get("breakers", {})
    return PortfolioOut(
        mode=state.get("mode", "paper"),
        as_of=snapshot.updated_at,
        stale=now - snapshot.updated_at > STALE_AFTER,
        cash=_d(state["cash"]),
        equity=_d(state["equity"]),
        trading_capital=_d(state["trading_capital"]),
        exposure=exposure,
        pnl_today=_d(state["equity"]) - _d(state.get("day_start_equity", state["equity"])),
        pnl_total=realized_pnl(db) + unrealized,
        positions=held,
        breakers=BreakersOut(
            killed=bool(breakers.get("killed")),
            halted=bool(breakers.get("halted")),
            reconciliation_halted=bool(breakers.get("reconciliation_halted")),
            entries_enabled=bool(breakers.get("entries_enabled")),
        ),
        pending_approvals=int(state.get("pending_approvals", 0)),
        simulated_transfers=state.get("simulated_transfers") is True,
    )


# ---------------------------------------------------------------- orders and fills


def _order(r: OrderRow) -> OrderOut:
    return OrderOut(
        client_order_id=r.client_order_id,
        bot_id=r.bot_id,
        symbol=r.symbol,
        venue=r.venue,
        asset_class=r.asset_class,
        side=r.side,
        role=r.role,
        order_type=r.order_type,
        quantity=r.quantity,
        limit_price=r.limit_price,
        stop_price=r.stop_price,
        status=r.status,
        filled_quantity=r.filled_quantity,
        notional_filled=r.notional_filled,
        fees=r.fees,
        fee_quantity=r.fee_quantity,
        detail=r.detail,
        created_at=r.created_at,
        updated_at=r.updated_at,
    )


def orders(
    db: Engine, *, bot_id: str | None = None, status: str | None = None, limit: int = 100
) -> list[OrderOut]:
    query = select(OrderRow).order_by(OrderRow.created_at.desc(), OrderRow.id.desc()).limit(limit)
    if bot_id is not None:
        query = query.where(OrderRow.bot_id == bot_id)
    if status is not None:
        query = query.where(OrderRow.status == status)
    with Session(db) as session:
        return [_order(r) for r in session.scalars(query)]


def _fill_rows(db: Engine, bot_id: str | None, limit: int | None) -> list[FillOut]:
    query = (
        select(FillRow, OrderRow)
        .join(OrderRow, OrderRow.client_order_id == FillRow.client_order_id)
        .order_by(FillRow.at.desc(), FillRow.id.desc())
    )
    if bot_id is not None:
        query = query.where(OrderRow.bot_id == bot_id)
    if limit is not None:
        query = query.limit(limit)
    with Session(db) as session:
        return [
            FillOut(
                fill_id=f.fill_id,
                client_order_id=f.client_order_id,
                bot_id=o.bot_id,
                symbol=o.symbol,
                side=o.side,
                quantity=f.quantity,
                price=f.price,
                fee=f.fee,
                fee_quantity=f.fee_quantity,
                at=f.at,
            )
            for f, o in session.execute(query)
        ]


def trading_rules(db: Engine) -> dict[str, InstrumentSpec]:
    """The venue's rules for everything we have orders for, by symbol. Unknown ones are left out."""
    query = select(Instrument).where(
        exists().where(OrderRow.symbol == Instrument.symbol, OrderRow.venue == Instrument.venue)
    )
    with Session(db) as session:
        return {
            r.symbol: InstrumentSpec(
                InstrumentRef(r.symbol, r.venue, r.asset_class),
                r.quote_currency,
                r.tick_size,
                r.lot_step,
                r.min_notional,
                r.min_qty,
            )
            for r in session.scalars(query)
            if r.tick_size is not None and r.lot_step is not None
        }


def fills(db: Engine, *, bot_id: str | None = None, limit: int = 100) -> list[FillOut]:
    return _fill_rows(db, bot_id, limit)


# ---------------------------------------------------------------- commands


def command_out(command: Command, now: datetime, *, replayed: bool = False) -> CommandOut:
    status = command.status
    # The engine expires an old queued command on its next poll and never runs it; show that
    # now, even if the engine is down.
    if status is CommandStatus.QUEUED and now - command.created_at > MAX_AGE:
        status = CommandStatus.EXPIRED
    return CommandOut(
        id=command.id,
        kind=command.kind.value,
        status=status.value,
        actor=command.actor,
        reauthenticated=command.reauthenticated,
        payload=command.payload,
        result=command.result,
        created_at=command.created_at,
        finished_at=command.finished_at,
        replayed=replayed,
    )


# ---------------------------------------------------------------- bots


def _bot(
    row: Bot, state: dict[str, Any], held: Sequence[PositionOut], realized: dict[str, Decimal]
) -> BotOut:
    live = {b["id"]: b for b in state.get("bots", [])}.get(row.name, {})
    mine = [p for p in held if p.bot_id == row.name]
    return BotOut(
        id=row.name,
        strategy=row.strategy,
        asset_class=row.asset_class.value,
        allocation=row.allocation,
        allocation_currency=row.allocation_currency,
        max_open_positions=row.max_open_positions,
        autonomy=row.autonomy_level,
        status=row.status.value,
        crashed=live.get("crashed"),
        params=dict(row.params or {}),
        open_positions=len(mine),
        allocation_used=sum((p.quantity * p.average_price for p in mine), start=ZERO),
        unrealized_pnl=_total_if_known([p.unrealized_pnl for p in mine]),
        realized_pnl=realized.get(row.name, ZERO),
        limits=LossLimitsOut(**{name: getattr(row, name) for name in LOSS_CEILINGS}),
        losses=live.get("losses"),
    )


def _total_if_known(values: Sequence[Decimal | None]) -> Decimal | None:
    """The sum, or None if there is nothing to add up or any value is unknown."""
    known = [v for v in values if v is not None]
    return sum(known, start=ZERO) if values and len(known) == len(values) else None


def _realized_by_bot(db: Engine) -> dict[str, Decimal]:
    return {a.bot_id: a.realized_pnl for a in bot_analytics(all_fills(db))}


def current_bots() -> Select[Bot]:
    """Bots that still exist: a deleted (archived) bot keeps its row only so its history keeps
    its name (spec 013), and is hidden everywhere else."""
    return select(Bot).where(Bot.status != BotStatus.DELETED).order_by(Bot.name)


def bots(db: Engine, snapshot: Snapshot | None) -> list[BotOut]:
    state = snapshot.payload if snapshot else {}
    held = positions(state)
    realized = _realized_by_bot(db)
    with Session(db) as session:
        rows = session.scalars(current_bots())
        return [_bot(r, state, held, realized) for r in rows]


def bot(db: Engine, snapshot: Snapshot | None, bot_id: str) -> tuple[BotOut, list[PositionOut]]:
    state = snapshot.payload if snapshot else {}
    held = positions_in_context(db, state)
    with Session(db) as session:
        row = session.scalars(current_bots().where(Bot.name == bot_id)).first()
        if row is None:
            raise LookupError(bot_id)
        return _bot(row, state, held, _realized_by_bot(db)), [p for p in held if p.bot_id == bot_id]


# ---------------------------------------------------------------- proposals and research


def _summary(row: ResearchReportRow) -> ResearchSummaryOut:
    thesis = str(row.payload.get("thesis", ""))
    return ResearchSummaryOut(
        report_id=str(row.id),
        as_of=row.as_of,
        verdict=row.verdict,
        conviction=row.conviction,
        thesis=thesis[:THESIS_CHARS],
    )


def proposals(
    db: Engine, *, status: str | None = None, bot_id: str | None = None, limit: int = 100
) -> list[ProposalOut]:
    pending_first = case((ProposalRow.status == "pending", 0), else_=1)
    query = (
        select(ProposalRow)
        .order_by(pending_first, ProposalRow.created_at.desc(), ProposalRow.id)
        .limit(limit)
    )
    if status is not None:
        query = query.where(ProposalRow.status == status)
    if bot_id is not None:
        query = query.where(ProposalRow.bot_id == bot_id)
    out = []
    with Session(db) as session:
        for p in session.scalars(query):
            report = session.scalars(
                select(ResearchReportRow)
                .where(
                    ResearchReportRow.symbol == p.symbol, ResearchReportRow.as_of <= p.created_at
                )
                .order_by(ResearchReportRow.as_of.desc())
                .limit(1)
            ).first()
            out.append(
                ProposalOut(
                    id=p.id,
                    bot_id=p.bot_id,
                    symbol=p.symbol,
                    venue=p.venue,
                    asset_class=p.asset_class,
                    quantity=p.quantity,
                    entry_price=p.entry_price,
                    stop=p.stop,
                    reason=p.reason,
                    status=p.status,
                    decided_by=p.decided_by,
                    detail=p.detail,
                    created_at=p.created_at,
                    expires_at=p.expires_at,
                    research=_summary(report) if report is not None else None,
                )
            )
    return out


def _report(r: ResearchReportRow) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "symbol": r.symbol,
        "as_of": r.as_of,
        "model": r.model,
        "verdict": r.verdict,
        "conviction": r.conviction,
        "horizon_days": r.horizon_days,
        "entry_price": r.entry_price,
        "cost_usd": r.cost_usd,
        "unverified_sources": r.unverified_sources,
    }


def reports(db: Engine, *, symbol: str | None = None, limit: int = 50) -> list[ReportOut]:
    query = select(ResearchReportRow).order_by(ResearchReportRow.as_of.desc()).limit(limit)
    if symbol is not None:
        query = query.where(ResearchReportRow.symbol == symbol)
    with Session(db) as session:
        return [ReportOut(**_report(r)) for r in session.scalars(query)]


def report(db: Engine, report_id: Any) -> ReportDetailOut | None:
    with Session(db) as session:
        row = session.get(ResearchReportRow, report_id)
        if row is None:
            return None
        return ReportDetailOut(**_report(row), report=dict(row.payload))


# ---------------------------------------------------------------- capital


def capital(db: Engine) -> list[CapitalAccountOut]:
    query = select(
        CapitalLedgerEntry.venue,
        CapitalLedgerEntry.currency,
        CapitalLedgerEntry.bucket,
        func.sum(CapitalLedgerEntry.amount),
    ).group_by(CapitalLedgerEntry.venue, CapitalLedgerEntry.currency, CapitalLedgerEntry.bucket)
    sums: dict[tuple[str, str], dict[LedgerBucket, Decimal]] = defaultdict(dict)
    with Session(db) as session:
        for venue, currency, bucket, total in session.execute(query):
            sums[(venue, currency)][bucket] = _d(total or 0)
    return [
        CapitalAccountOut(
            venue=venue,
            currency=currency,
            trading_capital=b.get(LedgerBucket.TRADING, ZERO),
            vault=b.get(LedgerBucket.VAULT, ZERO),
            paid_out=b.get(LedgerBucket.PAID_OUT, ZERO),
            # EXTERNAL and MARKET are contra accounts (negative = money in / gains).
            net_deposits=-b.get(LedgerBucket.EXTERNAL, ZERO),
            realized_pnl=-b.get(LedgerBucket.MARKET, ZERO),
        )
        for (venue, currency), b in sorted(sums.items())
    ]


def capital_totals(accounts: Sequence[CapitalAccountOut]) -> list[CapitalAccountOut]:
    """All venues added up, per currency (venue ``all``)."""
    by_currency: dict[str, list[CapitalAccountOut]] = defaultdict(list)
    for a in accounts:
        by_currency[a.currency].append(a)

    def total(rows: list[CapitalAccountOut], name: str) -> Decimal:
        return sum((getattr(r, name) for r in rows), start=ZERO)

    return [
        CapitalAccountOut(
            venue="all",
            currency=currency,
            trading_capital=total(rows, "trading_capital"),
            vault=total(rows, "vault"),
            paid_out=total(rows, "paid_out"),
            net_deposits=total(rows, "net_deposits"),
            realized_pnl=total(rows, "realized_pnl"),
        )
        for currency, rows in sorted(by_currency.items())
    ]


def ledger(
    db: Engine,
    *,
    before: int | None = None,
    entry_type: str | None = None,
    bucket: str | None = None,
    limit: int | None = 100,
) -> list[LedgerEntryOut]:
    """Newest first. ``limit=None`` returns every entry (CSV export)."""
    query = select(CapitalLedgerEntry).order_by(CapitalLedgerEntry.id.desc()).limit(limit)
    if before is not None:
        query = query.where(CapitalLedgerEntry.id < before)
    if entry_type is not None:
        query = query.where(CapitalLedgerEntry.entry_type == LedgerEntryType(entry_type))
    if bucket is not None:
        query = query.where(CapitalLedgerEntry.bucket == LedgerBucket(bucket))
    with Session(db) as session:
        return [
            LedgerEntryOut(
                id=r.id,
                group_id=str(r.entry_group_id),
                entry_type=r.entry_type.value,
                bucket=r.bucket.value,
                venue=r.venue,
                amount=r.amount,
                currency=r.currency,
                reference=r.reference,
                approved_by=r.approved_by,
                occurred_at=r.occurred_at,
            )
            for r in session.scalars(query)
        ]


def transfers(db: Engine, *, limit: int | None = 100) -> list[TransferOut]:
    query = (
        select(ExternalTransferRow).order_by(ExternalTransferRow.detected_at.desc()).limit(limit)
    )
    with Session(db) as session:
        return [
            TransferOut(
                id=r.id,
                venue=r.venue,
                amount=r.amount,
                currency=r.currency,
                detected_at=r.detected_at,
                note=r.note,
            )
            for r in session.scalars(query)
        ]


# ---------------------------------------------------------------- analytics


@dataclass
class _BotStats:
    trades: dict[str, Decimal] = field(default_factory=dict)  # sell order -> realized P&L
    fees: Decimal = ZERO
    curve: list[Decimal] = field(default_factory=list)  # cumulative realized after each fill


def bot_analytics(fill_list: Sequence[FillOut]) -> list[BotAnalyticsOut]:
    """Per bot: closed trades (one per exit order), win rate, realized P&L (average cost, net of
    fees), profit factor and the max drawdown of cumulative realized P&L."""
    stats: dict[str, _BotStats] = defaultdict(_BotStats)
    realized: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for f in fill_list:
        stats[f.bot_id].fees += f.fee + f.fee_quantity * f.price
    for r in realizations(fill_list):
        f, s = r.fill, stats[r.fill.bot_id]
        s.trades[f.client_order_id] = s.trades.get(f.client_order_id, ZERO) + r.pnl
        realized[f.bot_id] += r.pnl
        s.curve.append(realized[f.bot_id])
    out = []
    for bot_id in sorted(stats):
        s = stats[bot_id]
        results = list(s.trades.values())
        wins = sum(1 for r in results if r > 0)
        profit = sum((r for r in results if r > 0), start=ZERO)
        loss = -sum((r for r in results if r < 0), start=ZERO)
        out.append(
            BotAnalyticsOut(
                bot_id=bot_id,
                trades=len(results),
                wins=wins,
                win_rate=Decimal(wins) / len(results) if results else None,
                realized_pnl=realized[bot_id],
                fees=s.fees,
                gross_profit=profit,
                gross_loss=loss,
                profit_factor=profit / loss if loss > 0 else None,
                max_drawdown=_max_drawdown(s.curve),
            )
        )
    return out


def _max_drawdown(curve: Sequence[Decimal]) -> Decimal:
    peak, worst = ZERO, ZERO  # the curve starts at 0 before the first trade
    for value in curve:
        peak = max(peak, value)
        worst = max(worst, peak - value)
    return worst


def all_fills(db: Engine) -> list[FillOut]:
    return _fill_rows(db, None, None)


def external_flows(db: Engine, currency: str = "USD") -> list[tuple[datetime, Decimal]]:
    """Deposits (+) and withdrawals (-) over time, from the ledger's EXTERNAL contra account."""
    when = func.coalesce(CapitalLedgerEntry.occurred_at, CapitalLedgerEntry.created_at)
    query = (
        select(
            CapitalLedgerEntry.occurred_at, CapitalLedgerEntry.created_at, CapitalLedgerEntry.amount
        )
        .where(
            CapitalLedgerEntry.bucket == LedgerBucket.EXTERNAL,
            CapitalLedgerEntry.currency == currency,
        )
        .order_by(when, CapitalLedgerEntry.id)
    )
    with Session(db) as session:
        rows = session.execute(query).all()
    # Rows from before migration 0005 have no occurred_at; created_at is stored without a zone.
    return [
        (occurred or created.replace(tzinfo=UTC), -_d(amount)) for occurred, created, amount in rows
    ]


def benchmark_closes(db: Engine, symbol: str, until: datetime) -> list[tuple[datetime, Decimal]]:
    """Daily closes of the benchmark (empty when it has no stored bars)."""
    store = SqlBarStore(db)
    ref = next((r for r in store.list_instruments() if r.symbol == symbol.upper()), None)
    if ref is None:
        return []
    start = datetime(2000, 1, 1, tzinfo=UTC)
    return [(b.ts, b.close) for b in store.read_bars(ref, Timeframe.D1, start, until)]
