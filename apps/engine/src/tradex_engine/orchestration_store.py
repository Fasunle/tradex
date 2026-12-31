"""DB adapters for the orchestrator (spec 009): approval queue, research reports, bots."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from decimal import Decimal

from sqlalchemy import Engine, delete, exists, or_, select
from sqlalchemy.orm import Session

from tradex_core.clock import Clock
from tradex_core.market import AssetClass, InstrumentRef
from tradex_db.models import Bot as BotRow
from tradex_db.models import (
    BotDailyMarkRow,
    BotLossStateRow,
    BotStatus,
    CapitalLedgerEntry,
    OrderRow,
    ProposalRow,
    TradeDecisionRow,
)
from tradex_db.research_store import SqlResearchStore, StoredReport
from tradex_orchestrator.approvals import PendingProposal, ProposalStatus
from tradex_orchestrator.autonomy import Autonomy
from tradex_orchestrator.fusion import MAX_REPORT_AGE, ReportVerdict, ReportView
from tradex_orchestrator.journal import DecisionRecord
from tradex_risk.bots import Bot
from tradex_risk.limits import LOSS_CEILINGS, LossLimits
from tradex_risk.loss_state import LossState

_ZERO = Decimal(0)
_AUTONOMY = {0: Autonomy.L0, 1: Autonomy.L1, 2: Autonomy.L2}  # L3 is not supported in v1


def _proposal(row: ProposalRow) -> PendingProposal:
    return PendingProposal(
        id=row.id,
        bot_id=row.bot_id,
        ref=InstrumentRef(row.symbol, row.venue, AssetClass(row.asset_class)),
        quantity=row.quantity,
        entry_price=row.entry_price,
        stop=row.stop,
        reason=row.reason,
        created_at=row.created_at,
        expires_at=row.expires_at,
        status=ProposalStatus(row.status),
        decided_by=row.decided_by,
        detail=row.detail,
        client_order_id=row.client_order_id,
    )


class SqlDecisionLog:
    """The trade journal (spec 019): one row per decision, never changed afterwards."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def record(self, decision: DecisionRecord) -> None:
        d = decision
        with Session(self._engine) as session, session.begin():
            session.add(
                TradeDecisionRow(
                    at=d.at,
                    bot_id=d.bot_id,
                    strategy=d.strategy,
                    params=dict(d.params),
                    symbol=d.ref.symbol,
                    asset_class=d.ref.asset_class.value,
                    intent=d.intent.value,
                    price=d.price,
                    stop=d.stop,
                    strength=None if d.strength is None else round(Decimal(str(d.strength)), 6),
                    reason=d.reason[:1000],
                    regime=d.regime,
                    facts=dict(d.facts),
                    outcome=d.outcome.value,
                    detail=d.detail[:500],
                    reservation_id=d.reservation_id,
                    client_order_id=d.client_order_id,
                )
            )


class SqlApprovalStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def get(self, proposal_id: str) -> PendingProposal | None:
        with Session(self._engine) as session:
            row = session.get(ProposalRow, proposal_id)
            return None if row is None else _proposal(row)

    def put(self, proposal: PendingProposal) -> None:
        with Session(self._engine) as session, session.begin():
            row = session.get(ProposalRow, proposal.id)
            if row is None:
                row = ProposalRow(
                    id=proposal.id,
                    bot_id=proposal.bot_id,
                    symbol=proposal.ref.symbol,
                    venue=proposal.ref.venue,
                    asset_class=proposal.ref.asset_class.value,
                    quantity=proposal.quantity,
                    entry_price=proposal.entry_price,
                    stop=proposal.stop,
                    reason=proposal.reason[:1000],
                    created_at=proposal.created_at,
                    expires_at=proposal.expires_at,
                )
                session.add(row)
            row.status = proposal.status.value
            row.decided_by = proposal.decided_by
            row.detail = proposal.detail[:500]
            row.client_order_id = proposal.client_order_id

    def pending(self) -> list[PendingProposal]:
        query = (
            select(ProposalRow)
            .where(ProposalRow.status == ProposalStatus.PENDING.value)
            .order_by(ProposalRow.created_at)
        )
        with Session(self._engine) as session:
            return [_proposal(r) for r in session.scalars(query)]

    def all(self) -> list[PendingProposal]:
        with Session(self._engine) as session:
            query = select(ProposalRow).order_by(ProposalRow.created_at)
            return [_proposal(r) for r in session.scalars(query)]


def report_view(stored: StoredReport) -> ReportView | None:
    """Map a stored report; an unknown verdict counts as no report (quant-only, reduced)."""
    try:
        verdict = ReportVerdict(stored.verdict)
    except ValueError:
        return None
    flags = stored.payload.get("red_flags")
    return ReportView(
        stored.symbol,
        verdict,
        stored.conviction,
        len(flags) if isinstance(flags, list) else 0,
        stored.as_of,
        stored.horizon_days,
    )


@dataclass
class DbReportSource:
    store: SqlResearchStore
    clock: Clock

    def latest(self, symbol: str) -> ReportView | None:
        stored = self.store.latest(symbol, self.clock.now() - MAX_REPORT_AGE)
        return None if stored is None else report_view(stored)


@dataclass(frozen=True, slots=True)
class BotConfig:
    bot: Bot
    strategy: str
    autonomy: Autonomy
    params: dict[str, object]


def loss_limits(row: BotRow) -> LossLimits:
    return LossLimits(**{name: getattr(row, name) for name in LOSS_CEILINGS})


class SqlLossStore:
    """Each bot's P&L marks and tripped limits (spec 015)."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def get(self, bot_id: str) -> LossState | None:
        with Session(self._engine) as session:
            row = session.get(BotLossStateRow, bot_id)
            if row is None:
                return None
            return LossState(
                row.day,
                row.day_start_pnl,
                row.peak_pnl,
                row.last_pnl,
                day_stopped=row.day_stopped,
                halted=row.halted,
            )

    def put(self, bot_id: str, state: LossState) -> None:
        with Session(self._engine) as session, session.begin():
            session.merge(BotLossStateRow(bot_id=bot_id, **asdict(state)))

    def delete(self, bot_id: str) -> None:
        with Session(self._engine) as session, session.begin():
            session.execute(delete(BotLossStateRow).where(BotLossStateRow.bot_id == bot_id))


def load_bots(engine: Engine) -> list[BotConfig]:
    """Running and paused bots (halted ones stay off until you resume them; deleted ones are
    gone for good)."""
    off = (BotStatus.HALTED, BotStatus.DELETED)
    query = select(BotRow).where(BotRow.status.not_in(off)).order_by(BotRow.name)
    out = []
    with Session(engine) as session:
        for row in session.scalars(query):
            autonomy = _AUTONOMY.get(row.autonomy_level, Autonomy.L2)  # L3 runs as L2
            out.append(
                BotConfig(
                    Bot(
                        row.name,
                        row.strategy,
                        frozenset({row.asset_class}),
                        row.allocation,
                        row.max_open_positions,
                        paused=row.status is BotStatus.PAUSED,
                        limits=loss_limits(row),
                    ),
                    row.strategy,
                    autonomy,
                    dict(row.params or {}),
                )
            )
    return out


def bot_row(engine: Engine, name: str) -> BotRow | None:
    with Session(engine) as session:
        row = session.scalars(select(BotRow).where(BotRow.name == name)).first()
        if row is not None:
            session.expunge(row)
        return row


def update_bot(engine: Engine, name: str, **values: object) -> None:
    """Update one bot row by name (status, autonomy_level, allocation, params, limits)."""
    with Session(engine) as session, session.begin():
        row = session.scalars(select(BotRow).where(BotRow.name == name)).one()
        for key, value in values.items():
            setattr(row, key, value)


def insert_bot(engine: Engine, row: BotRow) -> None:
    with Session(engine) as session, session.begin():
        session.add(row)


def bot_has_history(engine: Engine, row: BotRow) -> bool:
    """True if anything refers to the bot: orders, proposals, ledger rows, or daily marks with
    money in them. Marks of a bot that sat at $0 doing nothing aren't history (spec 013)."""
    marked = (BotDailyMarkRow.bot_id == row.name) & or_(
        BotDailyMarkRow.allocation != _ZERO,
        BotDailyMarkRow.unrealized_pnl.is_not(None) & (BotDailyMarkRow.unrealized_pnl != _ZERO),
    )
    checks = (
        exists().where(OrderRow.bot_id == row.name),
        exists().where(ProposalRow.bot_id == row.name),
        exists().where(CapitalLedgerEntry.bot_id == row.id),
        exists().where(marked),
    )
    with Session(engine) as session:
        return any(session.scalar(select(check)) for check in checks)


def remove_bot_row(engine: Engine, name: str) -> None:
    """Remove a bot that never did anything, with its empty daily marks (its name is free)."""
    with Session(engine) as session, session.begin():
        session.execute(delete(BotDailyMarkRow).where(BotDailyMarkRow.bot_id == name))
        session.execute(delete(BotRow).where(BotRow.name == name))


__all__ = [
    "BotConfig",
    "DbReportSource",
    "SqlApprovalStore",
    "SqlLossStore",
    "bot_has_history",
    "bot_row",
    "insert_bot",
    "load_bots",
    "loss_limits",
    "remove_bot_row",
    "report_view",
    "update_bot",
]
