"""Append-only, double-entry capital ledger (doc 09 §7).

Every movement is a group of postings that sums to zero per currency, so money is never created
or lost by bookkeeping. Balances are derived from the postings, never stored. ``EXTERNAL`` (your
bank/wallet side) and ``MARKET`` (realized trading P&L) are contra accounts and may go negative;
the three balances you see (trading, vault, paid out) never can.

In-memory for now; the OMS persists groups to the append-only ``capital_ledger`` table (Day 8).
"""

from __future__ import annotations

import enum
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from tradex_core.money import Money


class LedgerError(ValueError):
    """A movement would unbalance the books or make a balance negative."""


class Account(enum.StrEnum):
    TRADING = "trading"  # the capital cap: what the bot may use
    VAULT = "vault"  # locked: swept profits and unapproved deposits
    PAID_OUT = "paid_out"  # withdrawn to your bank/wallet
    EXTERNAL = "external"  # contra: money from outside (deposits)
    MARKET = "market"  # contra: realized trading gains (negative) and losses (positive)


NON_NEGATIVE = frozenset({Account.TRADING, Account.VAULT, Account.PAID_OUT})


class MovementKind(enum.StrEnum):
    DEPOSIT = "deposit"
    APPROVE_TO_TRADING = "approve_to_trading"  # vault → trading (sensitive)
    LOCK = "lock"  # trading → vault (cap lowered by you)
    REALIZED_PNL = "realized_pnl"
    SWEEP = "sweep"  # trading → vault by a sweep rule
    WITHDRAWAL = "withdrawal"


@dataclass(frozen=True, slots=True)
class Posting:
    account: Account
    amount: Money  # positive = into the account


@dataclass(frozen=True, slots=True)
class MovementGroup:
    seq: int
    kind: MovementKind
    venue: str
    at: datetime
    postings: tuple[Posting, ...]
    memo: str = ""
    approved_by: str | None = None


class Ledger:
    """Append-only: groups can be added, never changed or removed."""

    def __init__(self) -> None:
        self._groups: list[MovementGroup] = []
        self._balances: dict[tuple[str, Account, str], Decimal] = {}

    def __iter__(self) -> Iterator[MovementGroup]:
        return iter(tuple(self._groups))

    def __len__(self) -> int:
        return len(self._groups)

    def balance(self, venue: str, account: Account, currency: str) -> Money:
        return Money(self._balances.get((venue, account, currency.upper()), Decimal(0)), currency)

    def post(
        self,
        kind: MovementKind,
        venue: str,
        at: datetime,
        postings: Sequence[Posting],
        *,
        memo: str = "",
        approved_by: str | None = None,
    ) -> MovementGroup:
        """Validate and append one movement group atomically (all postings or none)."""
        if not venue:
            raise LedgerError("venue is required")
        if at.tzinfo is None:
            raise LedgerError("timestamp must be timezone-aware")
        if len(postings) < 2:  # noqa: PLR2004 - double entry needs two sides
            raise LedgerError("a movement needs at least two postings")
        totals: dict[str, Decimal] = {}
        for p in postings:
            totals[p.amount.currency] = totals.get(p.amount.currency, Decimal(0)) + p.amount.amount
        unbalanced = {c: t for c, t in totals.items() if t != 0}
        if unbalanced:
            raise LedgerError(f"postings do not sum to zero: {unbalanced}")
        after = dict(self._balances)
        for p in postings:
            key = (venue, p.account, p.amount.currency)
            after[key] = after.get(key, Decimal(0)) + p.amount.amount
            if p.account in NON_NEGATIVE and after[key] < 0:
                raise LedgerError(f"{p.account} balance at {venue} would go negative")
        group = MovementGroup(
            len(self._groups) + 1, kind, venue, at, tuple(postings), memo, approved_by
        )
        self._groups.append(group)
        self._balances = after
        return group
