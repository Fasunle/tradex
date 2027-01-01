"""Reconciliation (spec 008): our books against the broker's, on a timer and after fills.

- **Positions:** any difference above one lot step that is still there on a second reading halts
  new entries (reconciliation breaker, manual reset with a written reason). Exits stay allowed.
- **Fees in the coin (spec 020)** are booked first. While a buy is still filling, or the broker
  can't be read, a difference no larger than that fee doesn't halt.
- **Opening balance (spec 014):** the first run with an empty ledger books the broker's cash to
  the vault, once. Not if there are already fills or positions: that cash can't be explained.
- **Cash:** broker cash vs (baseline + the cash our own fills moved). A difference above the
  tolerance is an external transfer: a deposit goes to the vault, a withdrawal comes out of the
  vault first and lowers trading capital if it's bigger (doc 09). Both are reported. A withdrawal
  bigger than everything we have, or a broker we can't read, halts entries.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Protocol

from tradex_capital.book import CapitalBook
from tradex_capital.ledger import LedgerError
from tradex_core.clock import Clock
from tradex_execution.broker import Broker, BrokerError
from tradex_execution.oms import EventSink, OrderManager


class ReconcileGate(Protocol):
    def halt_reconciliation(self, detail: str) -> None: ...

    def record_error(self) -> bool: ...


@dataclass(frozen=True, slots=True)
class Mismatch:
    symbol: str
    ours: Decimal
    broker: Decimal


@dataclass(frozen=True, slots=True)
class ReconcileReport:
    at: datetime
    mismatches: tuple[Mismatch, ...] = ()
    cash_difference: Decimal = Decimal(0)
    transfer: Decimal | None = None  # + deposit, - withdrawal
    halted: bool = False
    notes: tuple[str, ...] = ()


def compare_positions(
    ours: Mapping[str, Decimal],
    broker: Mapping[str, Decimal],
    lot_steps: Mapping[str, Decimal],
) -> list[Mismatch]:
    """Differences above one lot step (zero tolerance when the lot step is unknown)."""
    out = []
    for symbol in sorted(set(ours) | set(broker)):
        a, b = ours.get(symbol, Decimal(0)), broker.get(symbol, Decimal(0))
        if abs(a - b) > lot_steps.get(symbol, Decimal(0)):
            out.append(Mismatch(symbol, a, b))
    return out


@dataclass
class Reconciler:
    oms: OrderManager
    broker: Broker
    gate: ReconcileGate
    clock: Clock
    events: EventSink
    book: CapitalBook | None = None
    lot_steps: Mapping[str, Decimal] = field(default_factory=dict)
    cash_tolerance: Decimal = Decimal(1)
    _baseline: tuple[Decimal, Decimal] | None = None  # (broker cash, our fills' cash effect)

    def run(self) -> ReconcileReport:
        now = self.clock.now()
        try:
            mismatches, notes, theirs = self._compare()
            if mismatches:  # the account may just have caught up with a trade
                mismatches, notes, theirs = self._compare()
            account = self.broker.account()
        except BrokerError as exc:
            self.gate.record_error()
            return self._halt(now, f"broker unreadable: {exc}")
        halted = False
        if mismatches:
            detail = "; ".join(f"{m.symbol}: ours {m.ours}, broker {m.broker}" for m in mismatches)
            self.gate.halt_reconciliation(detail)
            self.events.emit("reconciliation_mismatch", {"detail": detail})
            halted = True
        effect = self.oms.cash_effect()
        if self._baseline is None:
            self._book_opening_balance(account.cash, now, notes, clean=not theirs)
            self._baseline = (account.cash, effect)
            notes.append("cash baseline set")
            return ReconcileReport(now, tuple(mismatches), halted=halted, notes=tuple(notes))
        base_cash, base_effect = self._baseline
        difference = account.cash - (base_cash + effect - base_effect)
        transfer = None
        if abs(difference) > self.cash_tolerance:
            transfer = difference
            halted = self._book_transfer(difference, now, notes) or halted
            self._baseline = (account.cash, effect)
        elif difference:
            notes.append(f"cash drift {difference} within tolerance")
        return ReconcileReport(now, tuple(mismatches), difference, transfer, halted, tuple(notes))

    def _compare(self) -> tuple[list[Mismatch], list[str], Mapping[str, Decimal]]:
        """What differs, notes, and the account's positions. Fees are booked from the same reading
        that's compared, so a trade in between can't look like a difference."""
        theirs = self.broker.positions()
        pending = self.oms.settle_fees(theirs)
        notes: list[str] = []
        found = compare_positions(self.oms.positions(), theirs, self.lot_steps)
        return self._without_pending_fees(found, pending, notes), notes, theirs

    @staticmethod
    def _without_pending_fees(
        found: list[Mismatch], pending: Mapping[str, Decimal], notes: list[str]
    ) -> list[Mismatch]:
        left = []
        for m in found:
            if 0 < m.ours - m.broker <= pending.get(m.symbol, Decimal(0)):
                notes.append(f"{m.symbol}: the fee of a buy can't be booked yet")
            else:
                left.append(m)
        return left

    def _book_opening_balance(
        self, cash: Decimal, at: datetime, notes: list[str], *, clean: bool
    ) -> None:
        """Book the cash a new install starts with. Not an ``external_transfer``: the equity
        history already starts at this cash, so it would count it twice."""
        if self.book is None or len(self.book.ledger) > 0 or cash <= 0:
            return
        if not clean or any(o.filled_quantity for o in self.oms.orders()):
            detail = "opening balance not booked: the ledger is empty but there are trades"
            self.events.emit("opening_balance_skipped", {"detail": detail})
            notes.append(detail)
            return
        self.book.deposit(cash, at, "opening balance")
        self.events.emit("opening_balance", {"amount": str(cash)})
        notes.append(f"opening balance of {cash} booked")

    def _book_transfer(self, amount: Decimal, at: datetime, notes: list[str]) -> bool:
        kind = "deposit" if amount > 0 else "withdrawal"
        self.events.emit("external_transfer", {"kind": kind, "amount": str(abs(amount))})
        notes.append(f"external {kind} of {abs(amount)} detected")
        if self.book is None:
            return False
        try:
            if amount > 0:
                self.book.deposit(amount, at, "detected at broker")
            else:
                result = self.book.withdrawal(-amount, at, "detected at broker")
                if result.alert:
                    self.events.emit(
                        "withdrawal_lowered_capital", {"from_trading": str(result.from_trading)}
                    )
                    notes.append(f"trading capital lowered by {result.from_trading}")
        except LedgerError as exc:
            self.gate.halt_reconciliation(f"capital ledger refused the {kind}: {exc}")
            notes.append(str(exc))
            return True
        return False

    def _halt(self, now: datetime, detail: str) -> ReconcileReport:
        self.gate.halt_reconciliation(detail)
        self.events.emit("reconciliation_mismatch", {"detail": detail})
        return ReconcileReport(now, halted=True, notes=(detail,))
