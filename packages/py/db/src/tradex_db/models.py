"""Foundation tables (spec 001). Other tables are added by the feature that owns them."""

from __future__ import annotations

import enum
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import JSON, CheckConstraint, Enum, ForeignKey, String, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from tradex_db.base import QUANTITY, Base


class AssetClass(enum.StrEnum):
    EQUITY = "equity"
    CRYPTO = "crypto"
    FX = "fx"


class BotStatus(enum.StrEnum):
    RUNNING = "running"
    PAUSED = "paused"
    HALTED = "halted"


class LedgerEntryType(enum.StrEnum):
    DEPOSIT = "deposit"
    WITHDRAWAL = "withdrawal"
    REALIZED_PNL = "realized_pnl"
    FEE = "fee"
    SWEEP_TO_VAULT = "sweep_to_vault"
    UNLOCK_FROM_VAULT = "unlock_from_vault"
    ALLOCATION_CHANGE = "allocation_change"


class LedgerBucket(enum.StrEnum):
    TRADING = "trading"
    VAULT = "vault"
    EXTERNAL = "external"


def _enum(e: type[enum.StrEnum], name: str) -> Enum:
    return Enum(
        e, name=name, values_callable=lambda x: [m.value for m in x], native_enum=False, length=32
    )


class Instrument(Base):
    __tablename__ = "instruments"
    __table_args__ = (
        CheckConstraint("tick_size > 0", name="tick_size_positive"),
        CheckConstraint("lot_step > 0", name="lot_step_positive"),
        UniqueConstraint("venue", "symbol", name="uq_instruments_venue_symbol"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32))
    venue: Mapped[str] = mapped_column(String(32))
    asset_class: Mapped[AssetClass] = mapped_column(_enum(AssetClass, "asset_class"))
    quote_currency: Mapped[str] = mapped_column(String(10))
    tick_size: Mapped[Decimal] = mapped_column(QUANTITY)
    lot_step: Mapped[Decimal] = mapped_column(QUANTITY)
    min_notional: Mapped[Decimal | None]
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
    allocation: Mapped[Decimal]
    allocation_currency: Mapped[str] = mapped_column(String(10))
    max_open_positions: Mapped[int] = mapped_column(default=5)
    autonomy_level: Mapped[int] = mapped_column(default=1)
    status: Mapped[BotStatus] = mapped_column(
        _enum(BotStatus, "bot_status"), default=BotStatus.PAUSED
    )
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class CapitalLedgerEntry(Base):
    """Append-only, double-entry capital ledger (ai-docs/09 §7).

    UPDATE and DELETE are blocked by a database trigger (migration 0001).

    Every movement is written as a group of entries (``entry_group_id``) whose amounts sum to zero
    per currency, e.g. a sweep is -X in ``trading`` and +X in ``vault``.
    """

    __tablename__ = "capital_ledger"
    __table_args__ = (CheckConstraint("amount <> 0", name="amount_non_zero"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    entry_group_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    entry_type: Mapped[LedgerEntryType] = mapped_column(_enum(LedgerEntryType, "ledger_entry_type"))
    bucket: Mapped[LedgerBucket] = mapped_column(_enum(LedgerBucket, "ledger_bucket"))
    venue: Mapped[str] = mapped_column(String(32))
    bot_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("bots.id"))
    amount: Mapped[Decimal]
    currency: Mapped[str] = mapped_column(String(10))
    reference: Mapped[str | None] = mapped_column(String(128))
    approved_by: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class AuditLog(Base):
    """Hash-chained audit trail (ai-docs/08 §2.9). Hashes computed by ``tradex_core.audit``."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    occurred_at: Mapped[datetime]
    actor: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64), unique=True)
