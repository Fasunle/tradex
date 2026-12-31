"""Foundation tables (spec 001). Other tables are added by the feature that owns them."""

from __future__ import annotations

import enum
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Enum,
    ForeignKey,
    Index,
    PrimaryKeyConstraint,
    String,
    UniqueConstraint,
    Uuid,
    false,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from tradex_core.market import AssetClass
from tradex_db.base import QUANTITY, Base
from tradex_db.types import ExactNumeric, UtcDateTime

__all__ = [
    "AssetClass",
    "AuditLog",
    "Bot",
    "BotDailyMarkRow",
    "BotStatus",
    "CapitalLedgerEntry",
    "EngineCommandRow",
    "EngineSnapshotRow",
    "EquityPointRow",
    "ExternalTransferRow",
    "FillRow",
    "GoalsRow",
    "Instrument",
    "LedgerBucket",
    "LedgerEntryType",
    "OrderRow",
    "PriceBar",
    "ProposalRow",
    "ResearchReportRow",
    "SessionRow",
    "UserRow",
]


class BotStatus(enum.StrEnum):
    RUNNING = "running"
    PAUSED = "paused"
    HALTED = "halted"
    DELETED = "deleted"  # archived (spec 013): hidden everywhere, name kept for its history


class LedgerEntryType(enum.StrEnum):
    DEPOSIT = "deposit"
    WITHDRAWAL = "withdrawal"
    REALIZED_PNL = "realized_pnl"
    FEE = "fee"
    SWEEP_TO_VAULT = "sweep_to_vault"
    UNLOCK_FROM_VAULT = "unlock_from_vault"
    ALLOCATION_CHANGE = "allocation_change"
    # Movement kinds of tradex_capital (spec 008). The column is a plain VARCHAR(32) (non-native
    # enum without a CHECK), so new values need no DDL change.
    APPROVE_TO_TRADING = "approve_to_trading"
    LOCK = "lock"
    SWEEP = "sweep"


class LedgerBucket(enum.StrEnum):
    TRADING = "trading"
    VAULT = "vault"
    EXTERNAL = "external"
    PAID_OUT = "paid_out"
    MARKET = "market"


def _enum(e: type[enum.StrEnum], name: str) -> Enum:
    return Enum(
        e, name=name, values_callable=lambda x: [m.value for m in x], native_enum=False, length=32
    )


class Instrument(Base):
    __tablename__ = "instruments"
    __table_args__ = (
        CheckConstraint("tick_size > 0", name="tick_size_positive"),
        CheckConstraint("lot_step > 0", name="lot_step_positive"),
        CheckConstraint("min_qty > 0", name="min_qty_positive"),
        UniqueConstraint("venue", "symbol", name="uq_instruments_venue_symbol"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32))
    venue: Mapped[str] = mapped_column(String(32))
    asset_class: Mapped[AssetClass] = mapped_column(_enum(AssetClass, "asset_class"))
    quote_currency: Mapped[str] = mapped_column(String(10))
    # Trading rules come only from the venue. NULL = unknown = NOT tradable: sizing and order
    # code must refuse such instruments, never assume defaults (spec 002 change 1, fail closed).
    tick_size: Mapped[Decimal | None] = mapped_column(QUANTITY)
    lot_step: Mapped[Decimal | None] = mapped_column(QUANTITY)
    min_notional: Mapped[Decimal | None]
    min_qty: Mapped[Decimal | None] = mapped_column(QUANTITY)
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Bot(Base):
    """A bot = strategy x market x capital allocation (ai-docs/02 §3.9)."""

    __tablename__ = "bots"
    __table_args__ = (
        CheckConstraint("allocation >= 0", name="allocation_non_negative"),
        CheckConstraint("max_open_positions > 0", name="max_open_positions_positive"),
        CheckConstraint("autonomy_level BETWEEN 0 AND 3", name="autonomy_level_range"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    strategy: Mapped[str] = mapped_column(String(64))
    asset_class: Mapped[AssetClass] = mapped_column(_enum(AssetClass, "bot_asset_class"))
    allocation: Mapped[Decimal] = mapped_column(ExactNumeric())
    allocation_currency: Mapped[str] = mapped_column(String(10))
    max_open_positions: Mapped[int] = mapped_column(default=5)
    autonomy_level: Mapped[int] = mapped_column(default=1)
    status: Mapped[BotStatus] = mapped_column(
        _enum(BotStatus, "bot_status"), default=BotStatus.PAUSED
    )
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    # Its own loss limits, as fractions (spec 015). Ceilings live in tradex_risk.limits.
    stop_loss: Mapped[Decimal] = mapped_column(ExactNumeric(), default=Decimal("0.01"))
    risk_per_trade: Mapped[Decimal] = mapped_column(ExactNumeric(), default=Decimal("0.005"))
    daily_loss: Mapped[Decimal] = mapped_column(ExactNumeric(), default=Decimal("0.02"))
    max_loss: Mapped[Decimal] = mapped_column(ExactNumeric(), default=Decimal("0.10"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class CapitalLedgerEntry(Base):
    """Append-only, double-entry capital ledger (ai-docs/09 §7).

    UPDATE and DELETE are blocked by a database trigger (migration 0001).

    Every movement is written as a group of entries (``entry_group_id``) whose amounts sum to zero
    per currency, e.g. a sweep is -X in ``trading`` and +X in ``vault``.
    """

    __tablename__ = "capital_ledger"
    __table_args__ = (
        CheckConstraint("amount <> 0", name="amount_non_zero"),
        Index("ix_capital_ledger_venue_seq", "venue", "seq", "bucket", "currency", unique=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    entry_group_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    entry_type: Mapped[LedgerEntryType] = mapped_column(_enum(LedgerEntryType, "ledger_entry_type"))
    bucket: Mapped[LedgerBucket] = mapped_column(_enum(LedgerBucket, "ledger_bucket"))
    venue: Mapped[str] = mapped_column(String(32))
    bot_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("bots.id"))
    amount: Mapped[Decimal] = mapped_column(ExactNumeric())
    currency: Mapped[str] = mapped_column(String(10))
    reference: Mapped[str | None] = mapped_column(String(128))
    approved_by: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # Since 0005: the movement's sequence number per venue and when it happened, so a
    # CapitalBook can be rebuilt from the table. Old rows have NULLs.
    seq: Mapped[int | None]
    occurred_at: Mapped[datetime | None] = mapped_column(UtcDateTime())


class AuditLog(Base):
    """Hash-chained audit trail (ai-docs/08 §2.9). Hashes computed by ``tradex_core.audit``."""

    __tablename__ = "audit_log"

    # A unique prev_hash makes a fork impossible: two writers racing for the same tail can't
    # both insert (the loser retries on the new tail). See ``tradex_db.audit_store``.
    __table_args__ = (UniqueConstraint("prev_hash", name="uq_audit_log_prev_hash"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    occurred_at: Mapped[datetime] = mapped_column(UtcDateTime())
    actor: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64), unique=True)


class PriceBar(Base):
    """OHLCV history (spec 002). A TimescaleDB hypertable partitioned on ``ts`` (migration 0002)."""

    __tablename__ = "bars"
    __table_args__ = (
        PrimaryKeyConstraint("instrument_id", "timeframe", "ts", name="pk_bars"),
        # Postgres only: SQLite stores these decimals as text (types.ExactNumeric), where the
        # comparisons would be lexicographic. Data QA checks the same rules before every write.
        CheckConstraint(
            "open > 0 AND high > 0 AND low > 0 AND close > 0", name="prices_positive"
        ).ddl_if(dialect="postgresql"),
        CheckConstraint("high >= low", name="high_gte_low").ddl_if(dialect="postgresql"),
        CheckConstraint("volume >= 0", name="volume_non_negative").ddl_if(dialect="postgresql"),
    )

    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id"))
    timeframe: Mapped[str] = mapped_column(String(8))
    ts: Mapped[datetime] = mapped_column(UtcDateTime())
    open: Mapped[Decimal] = mapped_column(ExactNumeric())
    high: Mapped[Decimal] = mapped_column(ExactNumeric())
    low: Mapped[Decimal] = mapped_column(ExactNumeric())
    close: Mapped[Decimal] = mapped_column(ExactNumeric())
    volume: Mapped[Decimal] = mapped_column(ExactNumeric())


class ResearchReportRow(Base):
    """Claude research reports (spec 007): one row per deep dive, append-only in practice.

    ``payload`` holds the full validated ``ResearchReport``; the indexed columns are what the
    pipeline cache (latest per symbol), the orchestrator and the scorecard query.
    """

    __tablename__ = "research_reports"
    __table_args__ = (
        CheckConstraint("conviction BETWEEN 1 AND 5", name="conviction_range"),
        # Postgres only: ExactNumeric is text on SQLite (see PriceBar).
        CheckConstraint("cost_usd >= 0", name="cost_non_negative").ddl_if(dialect="postgresql"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    as_of: Mapped[datetime] = mapped_column(UtcDateTime(), index=True)
    model: Mapped[str] = mapped_column(String(64))
    verdict: Mapped[str] = mapped_column(String(16))
    conviction: Mapped[int]
    horizon_days: Mapped[int]
    entry_price: Mapped[Decimal | None] = mapped_column(ExactNumeric())
    cost_usd: Mapped[Decimal] = mapped_column(ExactNumeric())
    unverified_sources: Mapped[int] = mapped_column(default=0)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class OrderRow(Base):
    """Orders the OMS sent (spec 008). ``client_order_id`` is unique: the database is the last
    line of defence against sending one decision twice. Aggregates are kept in step with
    ``fills``; the OMS reloads open orders from here on restart."""

    __tablename__ = "orders"
    __table_args__ = (
        # Postgres only: ExactNumeric is text on SQLite (see PriceBar).
        CheckConstraint("quantity > 0", name="quantity_positive").ddl_if(dialect="postgresql"),
        CheckConstraint(
            "filled_quantity >= 0 AND filled_quantity <= quantity", name="filled_within_quantity"
        ).ddl_if(dialect="postgresql"),
        CheckConstraint(
            "fee_quantity >= 0 AND fee_quantity <= filled_quantity"
            " AND (fee_settled OR fee_quantity = 0)",
            name="coin_fee",
        ).ddl_if(dialect="postgresql"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    client_order_id: Mapped[str] = mapped_column(String(64), unique=True)
    bot_id: Mapped[str] = mapped_column(String(64), index=True)
    symbol: Mapped[str] = mapped_column(String(32))
    venue: Mapped[str] = mapped_column(String(32))
    asset_class: Mapped[str] = mapped_column(String(16))
    side: Mapped[str] = mapped_column(String(8))
    role: Mapped[str] = mapped_column(String(8))
    order_type: Mapped[str] = mapped_column(String(16))
    quantity: Mapped[Decimal] = mapped_column(ExactNumeric())
    limit_price: Mapped[Decimal] = mapped_column(ExactNumeric())
    stop_price: Mapped[Decimal | None] = mapped_column(ExactNumeric())
    attach_stop: Mapped[Decimal | None] = mapped_column(ExactNumeric())
    reservation_id: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20), index=True)
    broker_order_id: Mapped[str | None] = mapped_column(String(64))
    filled_quantity: Mapped[Decimal] = mapped_column(ExactNumeric())
    notional_filled: Mapped[Decimal] = mapped_column(ExactNumeric())
    fees: Mapped[Decimal] = mapped_column(ExactNumeric())  # in cash
    # Taken in the coin (spec 020): the position grew by this much less.
    fee_quantity: Mapped[Decimal] = mapped_column(
        ExactNumeric(), default=Decimal(0), server_default="0"
    )
    # The fee is known, even if it's 0. Until then no bot can buy more of the coin.
    fee_settled: Mapped[bool] = mapped_column(default=False, server_default=false())
    detail: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime())


class FillRow(Base):
    """Broker fills. ``fill_id`` is unique, so a fill replayed by the broker is stored once."""

    __tablename__ = "fills"
    __table_args__ = (
        CheckConstraint("quantity > 0 AND price > 0 AND fee >= 0", name="sane").ddl_if(
            dialect="postgresql"
        ),
        CheckConstraint("fee_quantity >= 0 AND fee_quantity < quantity", name="coin_fee").ddl_if(
            dialect="postgresql"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    fill_id: Mapped[str] = mapped_column(String(64), unique=True)
    client_order_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("orders.client_order_id"), index=True
    )
    quantity: Mapped[Decimal] = mapped_column(ExactNumeric())
    price: Mapped[Decimal] = mapped_column(ExactNumeric())
    fee: Mapped[Decimal] = mapped_column(ExactNumeric())
    fee_quantity: Mapped[Decimal] = mapped_column(
        ExactNumeric(), default=Decimal(0), server_default="0"
    )
    at: Mapped[datetime] = mapped_column(UtcDateTime())


class ExternalTransferRow(Base):
    """Deposits/withdrawals detected by balance reconciliation (positive = deposit)."""

    __tablename__ = "external_transfers"
    __table_args__ = (CheckConstraint("amount <> 0", name="amount_non_zero"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    venue: Mapped[str] = mapped_column(String(32))
    amount: Mapped[Decimal] = mapped_column(ExactNumeric())
    currency: Mapped[str] = mapped_column(String(10))
    detected_at: Mapped[datetime] = mapped_column(UtcDateTime())
    note: Mapped[str] = mapped_column(String(200), default="")


class ProposalRow(Base):
    """The L1 approval queue (spec 009). ``id`` is the risk-gate reservation id, so one decision
    can only ever be queued once. Pending rows are expired at start-up (reservations are in
    memory and don't survive a restart)."""

    __tablename__ = "proposals"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    bot_id: Mapped[str] = mapped_column(String(64), index=True)
    symbol: Mapped[str] = mapped_column(String(32))
    venue: Mapped[str] = mapped_column(String(32))
    asset_class: Mapped[str] = mapped_column(String(16))
    quantity: Mapped[Decimal] = mapped_column(ExactNumeric())
    entry_price: Mapped[Decimal] = mapped_column(ExactNumeric())
    stop: Mapped[Decimal | None] = mapped_column(ExactNumeric())
    reason: Mapped[str] = mapped_column(String(1000))
    status: Mapped[str] = mapped_column(String(16), index=True)
    decided_by: Mapped[str | None] = mapped_column(String(64))
    detail: Mapped[str] = mapped_column(String(500), default="")
    client_order_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime())


class UserRow(Base):
    """The single dashboard user (spec 010). The TOTP secret is encrypted with a key from the
    environment; the last accepted TOTP step blocks code reuse."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    totp_secret: Mapped[str] = mapped_column(String(255))
    last_totp_step: Mapped[int | None]
    failed_logins: Mapped[int] = mapped_column(default=0)
    first_failure_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    locked_until: Mapped[datetime | None] = mapped_column(UtcDateTime())
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())


class SessionRow(Base):
    """A login session. Only the SHA-256 of the cookie token is stored."""

    __tablename__ = "sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    last_seen_at: Mapped[datetime] = mapped_column(UtcDateTime())
    reauth_at: Mapped[datetime | None] = mapped_column(UtcDateTime())


class EngineCommandRow(Base):
    """A command from the API to the engine (spec 010). The engine is the only process that
    trades; the API only inserts rows here. ``idempotency_key`` makes replays harmless."""

    __tablename__ = "engine_commands"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    actor: Mapped[str] = mapped_column(String(64))
    reauthenticated: Mapped[bool] = mapped_column(default=False)
    status: Mapped[str] = mapped_column(String(16), index=True)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime())


class EngineSnapshotRow(Base):
    """Latest engine state for the API (portfolio, breakers, bots), written by the engine."""

    __tablename__ = "engine_snapshots"

    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime())


class GoalsRow(Base):
    """Your goal and risk profile (doc 04). One row (id 1); the engine reads it at start-up."""

    __tablename__ = "goals"

    id: Mapped[int] = mapped_column(primary_key=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime())


class EquityPointRow(Base):
    """Account equity over time for the dashboard chart (spec 011), written by the engine."""

    __tablename__ = "equity_points"

    at: Mapped[datetime] = mapped_column(UtcDateTime(), primary_key=True)
    equity: Mapped[Decimal] = mapped_column(ExactNumeric())
    cash: Mapped[Decimal] = mapped_column(ExactNumeric())
    trading_capital: Mapped[Decimal] = mapped_column(ExactNumeric())


class BotDailyMarkRow(Base):
    """A bot's allocation and unrealized P&L at the day's last state publish (spec 012 D2).

    Realized P&L isn't stored: it comes from fills, so every page uses the same walk. Bots are
    keyed by name, as everywhere the engine and API talk about them.
    """

    __tablename__ = "bot_daily_marks"

    bot_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    day: Mapped[date] = mapped_column(primary_key=True)
    allocation: Mapped[Decimal] = mapped_column(ExactNumeric())
    unrealized_pnl: Mapped[Decimal | None] = mapped_column(ExactNumeric())
    marked_at: Mapped[datetime] = mapped_column(UtcDateTime())


class TradeDecisionRow(Base):
    """Every trade a strategy decided on, with the market at that moment (spec 019). Only ever
    added to. ``reservation_id`` and ``client_order_id`` link it to its proposal and order."""

    __tablename__ = "trade_decisions"

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(UtcDateTime(), index=True)
    bot_id: Mapped[str] = mapped_column(String(80), index=True)
    strategy: Mapped[str] = mapped_column(String(64))
    params: Mapped[dict[str, Any]] = mapped_column(JSON)
    symbol: Mapped[str] = mapped_column(String(32))
    asset_class: Mapped[str] = mapped_column(String(16))
    intent: Mapped[str] = mapped_column(String(8))  # entry | exit
    price: Mapped[Decimal] = mapped_column(ExactNumeric())
    stop: Mapped[Decimal | None] = mapped_column(ExactNumeric())
    strength: Mapped[Decimal | None] = mapped_column(ExactNumeric())
    reason: Mapped[str] = mapped_column(String(1000))
    regime: Mapped[str] = mapped_column(String(16))
    facts: Mapped[dict[str, float | None]] = mapped_column(JSON)
    outcome: Mapped[str] = mapped_column(String(16))
    detail: Mapped[str] = mapped_column(String(500))
    reservation_id: Mapped[str | None] = mapped_column(String(64), index=True)
    client_order_id: Mapped[str | None] = mapped_column(String(64), index=True)


class BotLossStateRow(Base):
    """What a bot's loss limits are measured against (spec 015), stored so that a restart never
    forgets a loss. One row per bot, keyed by name."""

    __tablename__ = "bot_loss_states"

    bot_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    day: Mapped[date]
    day_start_pnl: Mapped[Decimal] = mapped_column(ExactNumeric())
    peak_pnl: Mapped[Decimal] = mapped_column(ExactNumeric())
    last_pnl: Mapped[Decimal] = mapped_column(ExactNumeric())
    day_stopped: Mapped[bool]
    halted: Mapped[bool]
