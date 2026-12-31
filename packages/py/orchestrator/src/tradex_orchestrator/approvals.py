"""The approval queue for L1 entries (spec 009).

A pending proposal holds its risk-gate reservation, so pending proposals can never together
exceed a limit. Approve → the order is built with a fresh price (stale if the price left the
band) and sent through the OMS. Reject, expiry, staleness or a restart → the reservation is
released exactly once. Every transition is idempotent and emitted as an event.
"""

from __future__ import annotations

import enum
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Protocol

from tradex_core.clock import Clock
from tradex_core.market import AssetClass, InstrumentRef, InstrumentSpec
from tradex_execution.model import Order, OrderRequest, OrderStatus
from tradex_execution.oms import EventSink
from tradex_execution.orders import OrderBuildError, band, build_entry
from tradex_risk.model import CheckResult, Decision

DEFAULT_TTL = {AssetClass.EQUITY: timedelta(hours=4), AssetClass.CRYPTO: timedelta(hours=1)}


class ProposalStatus(enum.StrEnum):
    PENDING = "pending"
    APPROVED = "approved"  # order sent
    REJECTED = "rejected"
    EXPIRED = "expired"
    STALE = "stale"  # price moved out of the band before approval
    FAILED = "failed"  # approved, but the order couldn't be built or was rejected


FINISHED = frozenset(ProposalStatus) - {ProposalStatus.PENDING}


@dataclass(frozen=True, slots=True)
class PendingProposal:
    id: str  # = the reservation id (one proposal per reservation)
    bot_id: str
    ref: InstrumentRef
    quantity: Decimal
    entry_price: Decimal
    stop: Decimal | None
    reason: str
    created_at: datetime
    expires_at: datetime
    status: ProposalStatus = ProposalStatus.PENDING
    decided_by: str | None = None
    detail: str = ""
    client_order_id: str | None = None

    @property
    def reservation_id(self) -> str:
        return self.id


class ApprovalStore(Protocol):
    def get(self, proposal_id: str) -> PendingProposal | None: ...

    def put(self, proposal: PendingProposal) -> None: ...

    def pending(self) -> list[PendingProposal]: ...


class InMemoryApprovalStore:
    def __init__(self) -> None:
        self._items: dict[str, PendingProposal] = {}

    def get(self, proposal_id: str) -> PendingProposal | None:
        return self._items.get(proposal_id)

    def put(self, proposal: PendingProposal) -> None:
        self._items[proposal.id] = proposal

    def pending(self) -> list[PendingProposal]:
        return [p for p in self._items.values() if p.status is ProposalStatus.PENDING]

    def all(self) -> list[PendingProposal]:
        return list(self._items.values())


class ReservationGate(Protocol):
    def release(self, reservation_id: str) -> bool: ...


class OrderSubmitter(Protocol):
    def submit(self, request: OrderRequest) -> Order: ...


class ApprovalQueue:
    def __init__(
        self,
        store: ApprovalStore,
        gate: ReservationGate,
        oms: OrderSubmitter,
        clock: Clock,
        events: EventSink,
        *,
        specs: Mapping[InstrumentRef, InstrumentSpec],
        last_price: Callable[[InstrumentRef], Decimal],
        ttl: Mapping[AssetClass, timedelta] = DEFAULT_TTL,
        blocked: Callable[[str], str | None] = lambda _bot_id: None,
    ) -> None:
        """``blocked`` says why a bot may not enter right now: its loss limits (spec 015) or a
        halt after the proposal was made (spec 016)."""
        self._store = store
        self._gate = gate
        self._oms = oms
        self._clock = clock
        self._events = events
        self._specs = specs
        self._last_price = last_price
        self._ttl = ttl
        self._blocked = blocked
        self._lock = threading.Lock()

    def enqueue(
        self,
        decision: Decision,
        *,
        bot_id: str,
        ref: InstrumentRef,
        entry_price: Decimal,
        reason: str,
    ) -> PendingProposal:
        if not decision.approved or decision.reservation_id is None:
            raise ValueError("only approved decisions with a reservation can be queued")
        now = self._clock.now()
        item = PendingProposal(
            decision.reservation_id,
            bot_id,
            ref,
            decision.quantity,
            entry_price,
            decision.stop,
            reason,
            now,
            now + self._ttl[ref.asset_class],
        )
        with self._lock:
            self._store.put(item)
        self._emit("proposal_queued", item)
        return item

    def approve(self, proposal_id: str, by: str) -> PendingProposal | None:
        """Send the order. Returns the updated proposal (None if unknown). Idempotent."""
        with self._lock:
            item = self._store.get(proposal_id)
            if item is None or item.status is not ProposalStatus.PENDING:
                return item
            prepared = self._prepare(item, by)
            if isinstance(prepared, PendingProposal):
                return prepared
            # From here the OMS owns the reservation: it commits on a fill, releases otherwise.
            sent = replace(
                item,
                status=ProposalStatus.APPROVED,
                decided_by=by,
                client_order_id=prepared.client_order_id,
            )
            self._store.put(sent)
        order = self._oms.submit(prepared)
        if order.status is OrderStatus.REJECTED:
            failed = replace(sent, status=ProposalStatus.FAILED, detail=order.detail)
            self._store.put(failed)
            self._emit("proposal_failed", failed)
            return failed
        self._emit("proposal_approved", sent)
        return sent

    def _prepare(self, item: PendingProposal, by: str) -> OrderRequest | PendingProposal:
        """The order to send, or the finished proposal when it can't be sent."""
        if self._clock.now() >= item.expires_at:
            return self._finish(item, ProposalStatus.EXPIRED, by, "expired before approval")
        why = self._blocked(item.bot_id)
        if why is not None:
            return self._finish(item, ProposalStatus.FAILED, by, why)
        spec = self._specs.get(item.ref)
        if spec is None:
            return self._finish(item, ProposalStatus.FAILED, by, "no trading rules")
        price = self._last_price(item.ref)
        if abs(price - item.entry_price) > item.entry_price * band(item.ref):
            detail = f"price {price} moved out of the band from {item.entry_price}"
            return self._finish(item, ProposalStatus.STALE, by, detail)
        decision = Decision(
            True,
            item.quantity,
            item.stop,
            (CheckResult("approved", True, by),),
            reservation_id=item.reservation_id,
        )
        try:
            return build_entry(decision, bot_id=item.bot_id, spec=spec, last_price=price)
        except OrderBuildError as exc:
            return self._finish(item, ProposalStatus.FAILED, by, str(exc))

    def pending(self) -> list[PendingProposal]:
        return self._store.pending()

    def get(self, proposal_id: str) -> PendingProposal | None:
        return self._store.get(proposal_id)

    def reject(self, proposal_id: str, by: str, reason: str = "") -> PendingProposal | None:
        with self._lock:
            item = self._store.get(proposal_id)
            if item is None or item.status is not ProposalStatus.PENDING:
                return item
            return self._finish(item, ProposalStatus.REJECTED, by, reason or "rejected")

    def reject_for_bot(self, bot_id: str, reason: str) -> list[PendingProposal]:
        """Reject everything a bot has waiting (it hit a loss limit, or you closed it)."""
        with self._lock:
            return [
                self._finish(p, ProposalStatus.REJECTED, None, reason)
                for p in self._store.pending()
                if p.bot_id == bot_id
            ]

    def expire_due(self) -> list[PendingProposal]:
        """Run every minute: expire proposals past their time."""
        now = self._clock.now()
        with self._lock:
            due = [p for p in self._store.pending() if now >= p.expires_at]
            return [self._finish(p, ProposalStatus.EXPIRED, None, "no answer in time") for p in due]

    def expire_all(self, reason: str) -> list[PendingProposal]:
        """At start-up: the gate's reservations didn't survive the restart (spec 009)."""
        with self._lock:
            return [
                self._finish(p, ProposalStatus.EXPIRED, None, reason) for p in self._store.pending()
            ]

    def _finish(
        self, item: PendingProposal, status: ProposalStatus, by: str | None, detail: str
    ) -> PendingProposal:
        done = replace(item, status=status, decided_by=by, detail=detail)
        self._store.put(done)
        self._gate.release(item.reservation_id)
        self._emit(f"proposal_{status}", done)
        return done

    def _emit(self, kind: str, item: PendingProposal) -> None:
        self._events.emit(
            kind,
            {
                "proposal_id": item.id,
                "bot_id": item.bot_id,
                "symbol": item.ref.symbol,
                "quantity": str(item.quantity),
                "status": item.status.value,
                "detail": item.detail,
            },
        )
