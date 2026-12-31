"""``OrderManager``: from a risk-approved order request to a reconciled fill, exactly once.

- **Idempotent:** an order is keyed by its deterministic client id. Submitting it again returns
  the stored order without calling the broker. After a lost response, the broker is **queried
  by client id before any retry**, so a retry can never place a second order.
- **Risk gate:** broker errors count toward the error breaker; a terminal entry commits (filled)
  or releases (rejected / cancelled / expired) its reservation, exactly once (the gate ignores
  repeats). While an entry is partly filled, the filled part counts in holdings *and* in the
  reservation: exposure is over-counted, never under-counted.
- **Protective stops:** bracket legs on venues that support them; otherwise a stop-limit placed
  by the OMS as soon as the entry stops filling. A holding without a working stop or exit is
  reported (``unprotected``) on every sync until it has one.
- **Fees in the coin** (spec 020): a crypto buy leaves less than it filled. The fee is booked once
  the account shows it; until then stops and exits assume the highest fee, so they never ask for
  more than the account has, and no other buy of the coin is sent, so each fee is one buy's.
- **One sell at a time:** an exit first cancels the bot's other sells of the instrument (its
  resting stop, an older exit) and sells only what's left. Otherwise the broker refuses it, or the
  stop could later sell shares the bot no longer holds. If that can't be confirmed, the exit isn't
  sent and whatever protects the position stays.
- **Small sells of a coin:** if the broker refuses one, the same or less isn't sent again for an
  hour, and it doesn't count toward the error breaker: it says nothing about the connection.
- **Fail closed:** an order whose outcome stays unknown is kept as ``submitted`` and re-checked
  on every sync; it's only given up (reservation released) once the broker says it doesn't exist.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Protocol

from tradex_core.clock import Clock
from tradex_core.market import InstrumentRef, InstrumentSpec
from tradex_core.money import round_down_to_step
from tradex_execution.broker import (
    Broker,
    BrokerError,
    OrderRejectedError,
)
from tradex_execution.fees import after_fee, match_fees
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
    is_small,
    protective_stop_id,
)
from tradex_execution.positions import OpenPosition, open_positions
from tradex_execution.ratelimit import RateLimitedError, TokenBucket
from tradex_execution.state import IllegalTransitionError, OverfillError, apply_fill, is_stale
from tradex_execution.state import transition as _transition

UNKNOWN_GRACE = timedelta(minutes=2)
REFUSED = "broker rejected"
RETRY_SMALL = timedelta(hours=1)  # how often a small sell the broker refused is tried again
REFUSED_SMALL = "the broker refused to sell so little in the last hour"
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

    def fills_of(self, client_order_id: str) -> list[Fill]: ...

    def book_fee(self, order: Order, shares: Mapping[str, Decimal]) -> None:
        """Store ``order`` and the coin fee of each of its fills, all or nothing."""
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

    def fills_of(self, client_order_id: str) -> list[Fill]:
        return [f for f in self.fills.values() if f.client_order_id == client_order_id]

    def book_fee(self, order: Order, shares: Mapping[str, Decimal]) -> None:
        booked = {f: replace(self.fills[f], fee_quantity=fee) for f, fee in shares.items()}
        self.fills.update(booked)
        self.put(order)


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
        coin_fees_enabled: bool = True,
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
        self._coin_fees_enabled = coin_fees_enabled
        self._lock = threading.RLock()
        self._fills_since: datetime | None = None
        self._told: set[str] = set()  # buys reported because their fee can't be settled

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
            if request.role is OrderRole.ENTRY:
                problem = self._coin_fee_problem(request.ref)
            else:
                if self.refused_lately(request):  # keep the stop that may be working
                    problem = REFUSED_SMALL
                elif request.role is OrderRole.EXIT:
                    request, problem = self._free_shares(request)
                if problem is None:
                    request, problem = self._only_free(request)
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
            self._sync(selling=(request.bot_id, request.ref))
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
                o.held_quantity if o.request.side is Side.BUY else -o.held_quantity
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
                if not is_small(order.request):
                    self._gate.record_error()
                return self._finish(order, OrderStatus.REJECTED, f"{REFUSED}: {exc}")
            except BrokerError:  # no answer, or one we can't read: it may have been placed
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
        return self._sync()

    def _sync(self, selling: tuple[str, InstrumentRef] | None = None) -> list[Order]:
        """``selling``: the position an exit is being prepared for; it gets no new stop, which
        would be in the exit's way."""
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
            try:
                self.settle_fees()
            except Exception as exc:  # whatever went wrong, the stops below must be placed
                self._gate.record_error()
                detail = f"{type(exc).__name__}: {exc}"[:300]
                self._events.emit("coin_fee_failed", {"detail": detail})
            self._protect(selling)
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

    def _protect(self, selling: tuple[str, InstrumentRef] | None) -> None:
        """Place the missing stops of what the bots hold now (not of every past trade)."""
        orders = self._store.orders()
        known = {o.client_order_id: o for o in orders}
        for position in open_positions(orders, received=self.received, specs=self._specs):
            if (position.bot_id, position.ref) == selling:
                continue
            missing = [
                e
                for e in position.entries
                if e.request.attach_stop is not None and not self._has_stop(e, known.get)
            ]
            for entry in missing:
                if not self._place_stop(entry, position):
                    self._emit("unprotected", entry)
            if not missing:
                self._report_uncovered(position)

    def _report_uncovered(self, position: OpenPosition) -> None:
        """Its stop was cancelled or lapsed, or part of it was sold. The loss guard places a new
        one. The coins kept for a fee that turned out lower may stay without (spec 020)."""
        fees = self._broker.coin_fees(position.ref.asset_class)
        kept = Decimal(0) if fees is None else position.bought * fees.taker
        buy = position.last_buy
        if position.stop is None or buy is None or position.uncovered <= kept:
            return
        detail = f"{position.uncovered} {position.ref.symbol} has no working stop"
        self._emit("unprotected", replace(buy, detail=detail))

    def _place_stop(self, entry: Order, position: OpenPosition) -> bool:
        req = entry.request
        if self._broker.supports_brackets(req.ref.asset_class):
            self._refresh_legs(entry)
            return self._has_stop(entry, self._store.get)  # else: not visible yet
        spec = self._specs.get(req.ref)
        if entry.is_open or spec is None:  # still filling: the stop goes on once it stops
            return False
        quantity = round_down_to_step(self.received(entry), spec.lot_step)
        if not 0 < quantity <= position.uncovered:
            return False
        placed = self.submit(build_protective_stop(req, filled=quantity, spec=spec))
        if placed.is_open:
            position.sells.append(placed)
        return placed.status is not OrderStatus.REJECTED

    def _refresh_legs(self, entry: Order) -> None:
        found, _ = self._query(entry.client_order_id)
        for leg in found.legs if found is not None else ():
            self._adopt_leg(leg)

    def _has_stop(self, entry: Order, find: Callable[[str], Order | None]) -> bool:
        cid = entry.client_order_id
        spec = self._specs.get(entry.request.ref)
        quantities = [entry.filled_quantity]
        if spec is not None:
            # Placed before or after the fee was known: either way it's this entry's stop.
            for received in (self._least_received(entry), entry.held_quantity):
                quantities.append(round_down_to_step(received, spec.lot_step))
        stops = (
            find(i)
            for i in (bracket_leg_id(cid), *(protective_stop_id(cid, q) for q in quantities))
        )
        return any(s is not None and s.status is not OrderStatus.REJECTED for s in stops)

    # ------------------------------------------------------------------ fees in the coin

    def settle_fees(self, there: Mapping[str, Decimal] | None = None) -> dict[str, Decimal]:
        """Book the coin fee of a finished buy once the account shows exactly that fee (spec 020).

        Args:
            there: The account's positions, if just read. Must be older than our own records, so
                that a fill in between shows as one we haven't booked.

        Returns the coins whose fee can't be judged yet (the buy is still filling, or the broker
        couldn't be read) with the most that fee may explain of a difference with the account.
        Any other difference is left alone: reconciliation then finds it and halts entries.
        """
        with self._lock:
            orders = self._store.orders()
            waiting: dict[InstrumentRef, list[Order]] = {}
            for order in orders:
                if self._awaits_fee(order):
                    waiting.setdefault(order.request.ref, []).append(order)
            if not waiting or not self._coin_fees_enabled:
                return {}
            if there is None:
                try:
                    there = self._broker.positions()
                except BrokerError:
                    self._gate.record_error()
            undecided = {}
            for ref, buys in waiting.items():
                if there is None or not self._all_booked(ref, buys, orders):
                    undecided[ref.symbol] = sum(
                        (o.filled_quantity - self._least_received(o) for o in buys), Decimal(0)
                    )
                    continue
                taken = _net(orders).get(ref.symbol, Decimal(0)) - there.get(ref.symbol, Decimal(0))
                # With more than one, nobody can tell which buy paid what.
                if len(buys) > 1 or not self._settle(buys[0], taken):
                    self._report_unsettled(buys, taken)
            return undecided

    def _report_unsettled(self, buys: list[Order], taken: Decimal) -> None:
        """Say once why no bot can buy the coin; the account gets a moment to catch up first."""
        for order in buys:
            cid, symbol = order.client_order_id, order.request.ref.symbol
            waited = self._clock.now() - order.updated_at
            if cid in self._told or waited < UNKNOWN_GRACE:
                continue
            self._told.add(cid)
            why = (
                f"the account shows a fee of {taken}, not the published one"
                if len(buys) == 1
                else f"{len(buys)} buys share one fee"
            )
            self._events.emit(
                "coin_fee_unsettled",
                {
                    "client_order_id": cid,
                    "bot_id": order.request.bot_id,
                    "symbol": symbol,
                    "detail": f"{why}; no bot can buy {symbol} until this is settled",
                },
            )

    def _settle(self, order: Order, taken: Decimal) -> bool:
        """Book ``taken`` if it's the published fee of this buy; False if it isn't."""
        cid = order.client_order_id
        fees = self._broker.coin_fees(order.request.ref.asset_class)
        shares = None if fees is None else match_fees(self._store.fills_of(cid), taken, fees)
        if shares is None:
            return False
        self._store.book_fee(replace(order, fee_quantity=taken, fee_settled=True), shares)
        self._events.emit(
            "coin_fee_booked",
            {
                "client_order_id": cid,
                "bot_id": order.request.bot_id,
                "symbol": order.request.ref.symbol,
                "fee_quantity": str(taken),
            },
        )
        return True

    def _awaits_fee(self, order: Order) -> bool:
        return (
            order.request.side is Side.BUY
            and order.filled_quantity > 0
            and not order.fee_settled
            and self._broker.coin_fees(order.request.ref.asset_class) is not None
        )

    def _all_booked(self, ref: InstrumentRef, buys: list[Order], orders: list[Order]) -> bool:
        """True if these buys are finished and we've booked every fill of the coin since then."""
        if any(o.is_open for o in buys):
            return False
        since = min(o.created_at for o in buys)
        return all(
            self._fills_known(o.client_order_id)
            for o in orders
            if o.request.ref == ref
            and o.status is not OrderStatus.REJECTED
            and (o.is_open or o.updated_at >= since)
        )

    def _coin_fee_problem(self, ref: InstrumentRef) -> str | None:
        """Why a buy can't be sent on a venue that takes its fee in the coin."""
        if self._broker.coin_fees(ref.asset_class) is None:
            return None
        if not self._coin_fees_enabled:
            return "booking coin fees is switched off"  # its stop would be refused
        unsettled = any(
            o.request.ref == ref
            and o.request.side is Side.BUY
            and (o.is_open or self._awaits_fee(o))
            for o in self._store.orders()
        )
        return f"another buy of {ref.symbol} isn't settled yet" if unsettled else None

    def _least_received(self, order: Order) -> Decimal:
        fees = self._broker.coin_fees(order.request.ref.asset_class)
        if fees is None:
            return order.filled_quantity
        return after_fee(order.filled_quantity, len(order.fill_ids), fees)

    def received(self, order: Order) -> Decimal:
        """What an order surely moved: exact once its coin fee is booked, until then the least."""
        return self._least_received(order) if self._awaits_fee(order) else order.held_quantity

    def refused_lately(self, request: OrderRequest) -> bool:
        """True if the broker refused such a small sell in the last hour, so it would again."""
        if request.role is not OrderRole.EXIT or not is_small(request):
            return False
        since = self._clock.now() - RETRY_SMALL
        return any(
            o.request.bot_id == request.bot_id
            and o.request.ref == request.ref
            and o.request.role is OrderRole.EXIT
            and o.request.quantity >= request.quantity
            and o.status is OrderStatus.REJECTED
            and o.detail.startswith(REFUSED)
            and o.updated_at > since
            for o in self._store.orders()
        )

    def _only_free(self, request: OrderRequest) -> tuple[OrderRequest, str | None]:
        """The sell order, cut down to what this bot surely has and no other order is selling:
        never another bot's holding, and nothing the broker would refuse as too small."""
        free = Decimal(0)
        for o in self._store.orders():
            if o.request.bot_id != request.bot_id or o.request.ref != request.ref:
                continue
            if o.request.side is Side.BUY:
                free += self.received(o)
            else:
                free -= o.filled_quantity + (o.remaining if o.is_open else 0)
        spec = self._specs.get(request.ref)
        if spec is not None:
            free = spec.sellable(free)
        if free <= 0:
            return request, "nothing left to sell"
        return replace(request, quantity=min(request.quantity, free)), None

    # ------------------------------------------------------------------ views

    def orders(self) -> list[Order]:
        """Every order we know about (read-only view for flatten and the state snapshot)."""
        return self._store.orders()

    def positions(self) -> dict[str, Decimal]:
        """Our position per symbol, from our own fills (what reconciliation compares)."""
        return _net(self._store.orders())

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


def _net(orders: Iterable[Order]) -> dict[str, Decimal]:
    out: dict[str, Decimal] = {}
    for order in orders:
        sign = 1 if order.request.side is Side.BUY else -1
        symbol = order.request.ref.symbol
        out[symbol] = out.get(symbol, Decimal(0)) + sign * order.held_quantity
    return {s: q for s, q in out.items() if q != 0}
