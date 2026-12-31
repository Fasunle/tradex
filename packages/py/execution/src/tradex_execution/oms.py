"""``OrderManager``: from a risk-approved order request to a reconciled fill, exactly once.

- **Idempotent:** an order is keyed by its deterministic client id. Submitting it again returns
  the stored order without calling the broker. After a lost response, the broker is **queried
  by client id before any retry**, so a retry can never place a second order.
- **Risk gate:** broker errors count toward the error breaker; a terminal entry commits (filled)
  or releases (rejected / cancelled / expired) its reservation, exactly once (the gate ignores
  repeats). While an entry is partly filled, the filled part counts in holdings *and* in the
  reservation: exposure is over-counted, never under-counted.
- **Protective stops:** bracket legs on venues that support them; otherwise a stop-limit placed
  by the OMS as soon as the entry stops filling. A filled entry without a stop is reported
  (``unprotected``) on every sync until it has one.
- **One sell at a time:** an exit first cancels the bot's other sells of the instrument (its
  resting stop, an older exit) and sells only what's left. Otherwise the broker refuses it, or the
  stop could later sell shares the bot no longer holds. If that can't be confirmed, the exit isn't
  sent and whatever protects the position stays.
- **Fail closed:** an order whose outcome stays unknown is kept as ``submitted`` and re-checked
  on every sync; it's only given up (reservation released) once the broker says it doesn't exist.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Protocol

from tradex_core.clock import Clock
from tradex_core.market import InstrumentRef, InstrumentSpec
from tradex_execution.broker import (
    Broker,
    BrokerError,
    BrokerUnavailableError,
    OrderRejectedError,
)
from tradex_execution.model import (
    TERMINAL,
    BrokerOrder,
    Fill,
    Order,
    OrderRequest,
    OrderRole,
    OrderStatus,
    OrderType,
    Side,
)
from tradex_execution.orders import (
    BRACKET_SUFFIX,
    bracket_leg_id,
    build_protective_stop,
    protective_stop_id,
)
from tradex_execution.ratelimit import RateLimitedError, TokenBucket
from tradex_execution.state import IllegalTransitionError, OverfillError, apply_fill, is_stale
from tradex_execution.state import transition as _transition

UNKNOWN_GRACE = timedelta(minutes=2)
FILL_LOOKBACK = timedelta(minutes=5)  # re-read recent fills each sync; duplicates are ignored


class OrderStore(Protocol):
    def get(self, client_order_id: str) -> Order | None: ...

    def put(self, order: Order) -> None: ...

    def open_orders(self) -> list[Order]: ...

    def orders(self) -> list[Order]: ...

    def add_fill(self, fill: Fill) -> None:
        """Keep the individual fill (the order row only holds aggregates). Called after ``put``
        of the order it belongs to; a fill id seen before must be ignored."""
        ...


class EventSink(Protocol):
    def emit(self, kind: str, payload: Mapping[str, Any]) -> None: ...


class GateLike(Protocol):
    """The part of ``tradex_risk.RiskGate`` the OMS uses."""

    def release(self, reservation_id: str) -> bool: ...

    def commit(self, reservation_id: str) -> bool: ...

    def record_error(self) -> bool: ...

    def record_success(self) -> None: ...


class DuplicateOrderError(RuntimeError):
    """An entry for this bot and instrument is already working."""


class InMemoryOrderStore:
    def __init__(self) -> None:
        self._orders: dict[str, Order] = {}
        self.fills: dict[str, Fill] = {}

    def get(self, client_order_id: str) -> Order | None:
        return self._orders.get(client_order_id)

    def put(self, order: Order) -> None:
        self._orders[order.client_order_id] = order

    def open_orders(self) -> list[Order]:
        return [o for o in self._orders.values() if o.is_open]

    def orders(self) -> list[Order]:
        return list(self._orders.values())

    def add_fill(self, fill: Fill) -> None:
        self.fills.setdefault(fill.fill_id, fill)


class OrderManager:
    def __init__(
        self,
        broker: Broker,
        gate: GateLike,
        store: OrderStore,
        clock: Clock,
        events: EventSink,
        *,
        specs: Mapping[InstrumentRef, InstrumentSpec],
        limiter: TokenBucket | None = None,
        attempts: int = 3,
        backoff_seconds: float = 1.0,
        max_wait_seconds: float = 30.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if attempts < 1:
            raise ValueError("attempts must be >= 1")
        self._broker = broker
        self._gate = gate
        self._store = store
        self._clock = clock
        self._events = events
        self._specs = dict(specs)
        self._limiter = limiter
        self._attempts = attempts
        self._backoff = backoff_seconds
        self._max_wait = max_wait_seconds
        self._sleep = sleep
        self._lock = threading.RLock()
        self._fills_since: datetime | None = None

    # ------------------------------------------------------------------ submit

    def submit(self, request: OrderRequest) -> Order:
        with self._lock:
            existing = self._store.get(request.client_order_id)
            if existing is not None:
                return existing  # idempotent: never a second broker call
            if request.role is OrderRole.ENTRY and self._working_entry(request):
                if request.reservation_id is not None:
                    self._gate.release(request.reservation_id)
                raise DuplicateOrderError(f"{request.bot_id} already has an entry on {request.ref}")
            problem = None
            if request.role is OrderRole.EXIT:
                request, problem = self._free_shares(request)
            now = self._clock.now()
            order = Order(request, OrderStatus.NEW, now, now)
            self._store.put(order)
            if problem is not None:
                return self._finish(order, OrderStatus.REJECTED, f"not sent: {problem}")
            if self._limiter is not None:
                try:
                    self._limiter.acquire(self._max_wait)
                except RateLimitedError as exc:
                    return self._finish(order, OrderStatus.REJECTED, f"not sent: {exc}")
            return self._send(order)

    def _working_entry(self, request: OrderRequest) -> bool:
        return any(
            o.request.role is OrderRole.ENTRY
            and o.request.bot_id == request.bot_id
            and o.request.ref == request.ref
            for o in self._store.open_orders()
        )

    def _working_sells(self, request: OrderRequest) -> list[Order]:
        return [
            o
            for o in self._store.open_orders()
            if o.request.side is Side.SELL
            and o.request.bot_id == request.bot_id
            and o.request.ref == request.ref
        ]

    def _free_shares(self, request: OrderRequest) -> tuple[OrderRequest, str | None]:
        """Cancel the other sells of this position. Returns the exit for what's left, and why it
        can't be sent (None if it can)."""
        others = [o.client_order_id for o in self._working_sells(request)]
        if not others:
            return request, None
        for cid in others:
            self.cancel(cid)
        for attempt in range(self._attempts):  # brokers cancel asynchronously
            if attempt:
                self._sleep(self._backoff * 2 ** (attempt - 1))
            self.sync()
            if not self._working_sells(request):
                break
        else:
            return request, "another sell order is still working"
        if not all(self._fills_known(cid) for cid in others):
            return request, "waiting for the fills of a cancelled sell order"
        left = min(request.quantity, self._held(request.bot_id, request.ref))
        if left <= 0:
            return request, "nothing left to sell"
        return replace(request, quantity=left), None

    def _fills_known(self, cid: str) -> bool:
        """True if we've booked every fill the broker counts for this order."""
        order, (found, _) = self._store.get(cid), self._query(cid)
        return (
            order is not None
            and found is not None
            and found.filled_quantity <= (order.filled_quantity)
        )

    def _held(self, bot_id: str, ref: InstrumentRef) -> Decimal:
        return sum(
            (
                o.filled_quantity if o.request.side is Side.BUY else -o.filled_quantity
                for o in self._store.orders()
                if o.request.bot_id == bot_id and o.request.ref == ref
            ),
            Decimal(0),
        )

    def _send(self, order: Order) -> Order:
        cid = order.client_order_id
        must_query = False
        for attempt in range(self._attempts):
            if attempt:
                self._sleep(self._backoff * 2 ** (attempt - 1))
            if must_query:
                found, ok = self._query(cid)
                if found is not None:
                    return self._acknowledged(order, found)
                if not ok:
                    continue  # still can't tell: never resubmit blind
                must_query = False
            try:
                ack = self._broker.submit(order.request)
            except OrderRejectedError as exc:
                self._gate.record_error()
                return self._finish(order, OrderStatus.REJECTED, f"broker rejected: {exc}")
            except BrokerUnavailableError:
                self._gate.record_error()
                must_query = True
                continue
            return self._acknowledged(order, ack)
        if must_query:
            found, _ = self._query(cid)
            if found is not None:
                return self._acknowledged(order, found)
        order = _transition(order, OrderStatus.SUBMITTED, self._clock.now(), "outcome unknown")
        self._store.put(order)
        self._emit("order_unknown", order)
        return order

    def _query(self, cid: str) -> tuple[BrokerOrder | None, bool]:
        try:
            return self._broker.get_order(cid), True
        except BrokerError:
            self._gate.record_error()
            return None, False

    def _acknowledged(self, order: Order, ack: BrokerOrder) -> Order:
        self._gate.record_success()
        order = replace(order, broker_order_id=ack.broker_order_id)
        order = _transition(order, OrderStatus.SUBMITTED, self._clock.now())
        order = self._apply_status(order, ack)
        self._emit("order_submitted", order)
        return order

    # ------------------------------------------------------------------ sync

    def cancel(self, client_order_id: str) -> bool:
        """Ask the broker to cancel. False if the broker couldn't be reached (counted as an
        error; the order stays open and the next sync settles it). Unknown or finished: True."""
        with self._lock:
            order = self._store.get(client_order_id)
            if order is None or not order.is_open:
                return True
            try:
                self._broker.cancel(client_order_id)
            except BrokerError:
                self._gate.record_error()
                self._emit("cancel_failed", order)
                return False
            self._refresh(order)
            return True

    def sync(self) -> list[Order]:
        """Pull fills and order states from the broker; place missing protective stops.

        Call on a timer and after restarts. Returns the orders that changed.
        """
        with self._lock:
            now = self._clock.now()
            changed: dict[str, Order] = {}
            # States first: this also registers bracket legs, so their fills map to us below.
            for order in self._store.open_orders():
                refreshed = self._refresh(order)
                if refreshed is not order:
                    changed[refreshed.client_order_id] = refreshed
            since = (self._fills_since or now - timedelta(days=7)) - FILL_LOOKBACK
            try:
                fills = self._broker.fills(since)
            except BrokerError:
                self._gate.record_error()
                return list(changed.values())
            for fill in fills:
                target = self._store.get(fill.client_order_id) or self._adopt_leg(
                    fill.client_order_id
                )
                if target is None:
                    self._events.emit("unknown_fill", {"client_order_id": fill.client_order_id})
                    continue
                try:
                    updated = apply_fill(target, fill)
                except OverfillError as exc:
                    self._gate.record_error()
                    self._events.emit(
                        "overfill",
                        {
                            "client_order_id": target.client_order_id,
                            "bot_id": target.request.bot_id,
                            "detail": str(exc),
                        },
                    )
                    continue
                if updated is not target:
                    self._store.put(updated)
                    self._store.add_fill(fill)
                    self._on_terminal(target, updated)
                    changed[updated.client_order_id] = updated
            self._fills_since = now
            self._protect()
            return list(changed.values())

    def _refresh(self, order: Order) -> Order:
        found, ok = self._query(order.client_order_id)
        if not ok:
            return order
        if found is None:
            age = self._clock.now() - order.updated_at
            if order.status is OrderStatus.SUBMITTED and age >= UNKNOWN_GRACE:
                return self._finish(order, OrderStatus.REJECTED, "not found at the broker")
            return order
        if found.legs:
            for leg in found.legs:
                self._adopt_leg(leg)
        return self._apply_status(order, found)

    def _apply_status(self, order: Order, view: BrokerOrder) -> Order:
        if view.status is order.status or is_stale(order, view.status):
            return order
        try:
            updated = _transition(order, view.status, self._clock.now(), view.detail)
        except IllegalTransitionError as exc:
            self._gate.record_error()
            self._events.emit(
                "illegal_transition",
                {
                    "client_order_id": order.client_order_id,
                    "bot_id": order.request.bot_id,
                    "detail": str(exc),
                },
            )
            return order
        if updated is not order:
            self._store.put(updated)
            self._on_terminal(order, updated)
        return updated

    def _finish(self, order: Order, status: OrderStatus, detail: str) -> Order:
        updated = replace(order, status=status, updated_at=self._clock.now(), detail=detail)
        self._store.put(updated)
        self._on_terminal(order, updated)
        return updated

    def _on_terminal(self, before: Order, after: Order) -> None:
        if before.status in TERMINAL or after.status not in TERMINAL:
            return
        res = after.request.reservation_id
        if res is not None:
            if after.status is OrderStatus.FILLED:
                self._gate.commit(res)
            else:
                self._gate.release(res)
        kind = "order_filled" if after.status is OrderStatus.FILLED else f"order_{after.status}"
        self._emit(kind, after)

    # ------------------------------------------------------------------ protective stops

    def _adopt_leg(self, client_order_id: str) -> Order | None:
        """Register a bracket stop leg the broker created for one of our entries."""
        existing = self._store.get(client_order_id)
        if existing is not None or not client_order_id.endswith(BRACKET_SUFFIX):
            return existing
        entry = self._store.get(client_order_id.removesuffix(BRACKET_SUFFIX))
        if entry is None or entry.request.attach_stop is None:
            return None
        now = self._clock.now()
        leg = OrderRequest(
            client_order_id=client_order_id,
            bot_id=entry.request.bot_id,
            ref=entry.request.ref,
            side=Side.SELL,
            role=OrderRole.STOP,
            order_type=OrderType.STOP_LIMIT,
            quantity=entry.request.quantity,
            limit_price=entry.request.attach_stop,
            stop_price=entry.request.attach_stop,
        )
        order = Order(leg, OrderStatus.ACCEPTED, now, now)
        self._store.put(order)
        return order

    def _protect(self) -> None:
        for entry in self._store.orders():
            req = entry.request
            if req.role is not OrderRole.ENTRY or req.attach_stop is None:
                continue
            if entry.filled_quantity == 0 or self._has_stop(entry):
                continue
            if self._broker.supports_brackets(req.ref.asset_class):
                self._refresh_legs(entry)
                if not self._has_stop(entry):
                    self._emit("unprotected", entry)  # bracket leg not visible yet
                continue
            if entry.is_open:  # still filling: the stop goes on once the entry stops filling
                self._emit("unprotected", entry)
                continue
            spec = self._specs.get(req.ref)
            if spec is None:
                self._emit("unprotected", entry)
                continue
            stop = build_protective_stop(req, filled=entry.filled_quantity, spec=spec)
            placed = self.submit(stop)
            if placed.status is OrderStatus.REJECTED:
                self._emit("unprotected", entry)

    def _refresh_legs(self, entry: Order) -> None:
        found, _ = self._query(entry.client_order_id)
        for leg in found.legs if found is not None else ():
            self._adopt_leg(leg)

    def _has_stop(self, entry: Order) -> bool:
        cid = entry.client_order_id
        for stop_id in (bracket_leg_id(cid), protective_stop_id(cid, entry.filled_quantity)):
            stop = self._store.get(stop_id)
            if stop is not None and stop.status is not OrderStatus.REJECTED:
                return True
        return False

    # ------------------------------------------------------------------ views

    def orders(self) -> list[Order]:
        """Every order we know about (read-only view for flatten and the state snapshot)."""
        return self._store.orders()

    def positions(self) -> dict[str, Decimal]:
        """Our position per symbol, from our own fills (what reconciliation compares)."""
        out: dict[str, Decimal] = {}
        for order in self._store.orders():
            sign = 1 if order.request.side is Side.BUY else -1
            symbol = order.request.ref.symbol
            out[symbol] = out.get(symbol, Decimal(0)) + sign * order.filled_quantity
        return {s: q for s, q in out.items() if q != 0}

    def cash_effect(self) -> Decimal:
        """Cash our own fills moved: buys cost notional + fees, sells bring notional - fees."""
        total = Decimal(0)
        for order in self._store.orders():
            sign = -1 if order.request.side is Side.BUY else 1
            total += sign * order.notional_filled - order.fees
        return total

    def _emit(self, kind: str, order: Order) -> None:
        self._events.emit(
            kind,
            {
                "client_order_id": order.client_order_id,
                "bot_id": order.request.bot_id,
                "symbol": order.request.ref.symbol,
                "side": order.request.side.value,
                "role": order.request.role.value,
                "status": order.status.value,
                "quantity": str(order.request.quantity),
                "filled": str(order.filled_quantity),
                "detail": order.detail,
            },
        )
