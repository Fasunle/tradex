"""CSV exports for your records and tax (doc 09 §6, spec 012 D6). Not tax advice.

Free-text cells (notes, references, symbols) that start with a formula character get a leading
``'`` so a spreadsheet shows them as text instead of running them. Numbers are ours (Decimal) and
stay plain, so ``-25.5`` is still a number when you open the file.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Literal

from tradex_api.schemas import LedgerEntryOut, TransferOut
from tradex_api.trades import ClosedTrade

ExportKind = Literal["transfers", "ledger", "realized"]
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def text(value: str | None) -> str:
    """A free-text cell, defused against formula injection."""
    v = value or ""
    return f"'{v}" if v.startswith(_FORMULA_START) else v


def number(value: Decimal) -> str:
    """A Decimal without exponent or trailing zeros: 10000, -25.5, 0."""
    return format(value.normalize(), "f") if value else "0"


def when(value: datetime | None) -> str:
    return value.isoformat() if value is not None else ""


def to_csv(header: Sequence[str], rows: Iterable[Sequence[str]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buffer.getvalue()


def transfers_csv(rows: Iterable[TransferOut]) -> str:
    return to_csv(
        ["detected_at", "venue", "currency", "amount", "note"],
        (
            [when(r.detected_at), text(r.venue), r.currency, number(r.amount), text(r.note)]
            for r in rows
        ),
    )


def ledger_csv(rows: Iterable[LedgerEntryOut]) -> str:
    return to_csv(
        [
            "id",
            "occurred_at",
            "entry_type",
            "bucket",
            "venue",
            "currency",
            "amount",
            "reference",
            "approved_by",
        ],
        (
            [
                str(r.id),
                when(r.occurred_at),
                r.entry_type,
                r.bucket,
                text(r.venue),
                r.currency,
                number(r.amount),
                text(r.reference),
                text(r.approved_by),
            ]
            for r in rows
        ),
    )


def realized_csv(trades: Iterable[ClosedTrade]) -> str:
    return to_csv(
        [
            "closed_at",
            "bot_id",
            "symbol",
            "quantity",
            "average_cost",
            "exit_price",
            "fees",
            "pnl",
            "opened_at",
        ],
        (
            [
                when(t.closed_at),
                text(t.bot_id),
                text(t.symbol),
                number(t.quantity),
                number(t.average_cost),
                number(t.exit_price),
                number(t.fees),
                number(t.pnl),
                when(t.opened_at),
            ]
            for t in trades
        ),
    )


__all__ = ["ExportKind", "ledger_csv", "number", "realized_csv", "text", "to_csv", "transfers_csv"]
