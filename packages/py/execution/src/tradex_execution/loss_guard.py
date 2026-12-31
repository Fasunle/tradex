"""``LossGuard``: enforces each bot's own loss limits after every order sync (spec 015).

For each bot with limits it works out the P&L, including open positions, and:

- **Daily or maximum loss reached:** blocks entries, rejects waiting proposals, cancels working
  entries and sells every position. Repeated on each check until the bot is flat.
- **Price below a position's stop on two checks in a row:** the resting stop didn't do its job
  (a gap, or a stop-limit left behind), so the position is sold with a new order. At once if no
  stop is working.
- **No working stop** (a day stop that lapsed, an exit that expired) on two checks in a row: a new
  stop is placed at the same level.

Fails closed: while a price is missing the loss can't be known, so the bot can't enter. Nothing
here can block an exit. States are stored, so a restart doesn't forget a loss.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime
from decimal import Decimal
from typing import Protocol

from tradex_core.clock import Clock
from tradex_core.market import InstrumentRef, InstrumentSpec
from tradex_execution.model import Order, OrderRequest, OrderRole, OrderStatus
from tradex_execution.oms import REFUSED_SMALL, EventSink
from tradex_execution.orders import (
    OrderBuildError,
    build_exit,
    build_replacement_stop,
    tradable,
)
from tradex_execution.positions import OpenPosition, PriceOf, bot_pnl, open_positions
from tradex_risk.bots import Bot
from tradex_risk.limits import LossLimits
from tradex_risk.loss_state import LossState, assess, resume

CHECKS = 2  # act on the second check in a row, so a stop that is filling gets its chance
UNKNOWN = "a price is missing, so the loss is unknown"
Key = tuple[str, InstrumentRef]


class LossStore(Protocol):
    def get(self, bot_id: str) -> LossState | None: ...

    def put(self, bot_id: str, state: LossState) -> None: ...

    def delete(self, bot_id: str) -> None: ...


class LossGate(Protocol):
    def set_loss_block(self, bot_id: str, detail: str | None) -> None: ...


class Orders(Protocol):
    def orders(self) -> list[Order]: ...

    def received(self, order: Order) -> Decimal: ...

    def submit(self, request: OrderRequest) -> Order: ...

    def refused_lately(self, request: OrderRequest) -> bool: ...

    def cancel(self, client_order_id: str) -> bool: ...


class InMemoryLossStore:
    def __init__(self) -> None:
        self._states: dict[str, LossState] = {}

    def get(self, bot_id: str) -> LossState | None:
        return self._states.get(bot_id)

    def put(self, bot_id: str, state: LossState) -> None:
        self._states[bot_id] = state

    def delete(self, bot_id: str) -> None:
        self._states.pop(bot_id, None)


class LossGuard:
    def __init__(
        self,
        oms: Orders,
        gate: LossGate,
        store: LossStore,
        clock: Clock,
        events: EventSink,
        *,
        specs: Mapping[InstrumentRef, InstrumentSpec],
        price: PriceOf,
        reject_proposals: Callable[[str, str], object],
    ) -> None:
        self._oms = oms
        self._gate = gate
        self._store = store
        self._clock = clock
        self._events = events
        self._specs = specs
        self._price = price
        self._reject = reject_proposals
        self._lock = threading.RLock()
        self._breached: dict[Key, int] = {}  # checks in a row below the stop
        self._bare: dict[Key, int] = {}  # checks in a row without a working stop
        self._reported: set[tuple[Key, str]] = set()

    def check(self, bots: Iterable[Bot]) -> None:
        """Call after every order sync and after a change to a bot."""
        with self._lock:
            prices: dict[InstrumentRef, Decimal | None] = {}

            def price(ref: InstrumentRef) -> Decimal | None:
                if ref not in prices:
                    prices[ref] = self._price(ref)
                return prices[ref]

            now = self._clock.now()
            for bot in bots:
                if bot.limits is not None:
                    self._check(bot, bot.limits, price, now)

    def state(self, bot_id: str) -> LossState | None:
        return self._store.get(bot_id)

    def resume(self, bot_id: str) -> None:
        """You resumed a halted bot: its maximum loss counts from its value now."""
        with self._lock:
            state = self._store.get(bot_id)
            if state is not None:
                self._store.put(bot_id, resume(state))

    def forget(self, bot_id: str) -> None:
        self._store.delete(bot_id)

    # ------------------------------------------------------------------ one bot

    def _check(self, bot: Bot, limits: LossLimits, price: PriceOf, now: datetime) -> None:
        before = self._store.get(bot.id)
        pnl = bot_pnl(self._oms.orders(), bot.id, price)
        state = before
        if pnl is not None:
            state = assess(limits, bot.allocation, before, pnl, now.date())
            if state != before:
                self._store.put(bot.id, state)
        tripped = state.blocked if state is not None else None
        self._gate.set_loss_block(bot.id, tripped or (UNKNOWN if pnl is None else None))
        if state is not None and tripped is not None:
            if before is None or before.blocked != tripped:
                self._report_trip(bot, state, tripped)
            self._stand_down(bot.id, tripped, price, now)
            return
        for position in self._positions(bot.id):
            self._watch(position, limits, price(position.ref), now)

    def _report_trip(self, bot: Bot, state: LossState, detail: str) -> None:
        self._events.emit(
            "bot_loss_limit",
            {
                "bot_id": bot.id,
                "detail": detail,
                "lost_today": str(state.lost_today),
                "lost_from_peak": str(state.lost_from_peak),
                "allocation": str(bot.allocation),
            },
        )

    def _positions(self, bot_id: str) -> list[OpenPosition]:
        orders = self._oms.orders()
        held = open_positions(orders, received=self._oms.received, specs=self._specs)
        return [p for p in held if p.bot_id == bot_id]

    def _stand_down(self, bot_id: str, reason: str, price: PriceOf, now: datetime) -> None:
        self._reject(bot_id, reason)
        self._cancel_entries(bot_id)
        for position in self._positions(bot_id):
            self._close(position, price(position.ref), now)

    def _cancel_entries(self, bot_id: str, ref: InstrumentRef | None = None) -> None:
        for order in self._oms.orders():
            req = order.request
            mine = req.bot_id == bot_id and ref in {None, req.ref}
            if mine and order.is_open and req.role is OrderRole.ENTRY:
                self._oms.cancel(order.client_order_id)

    # ------------------------------------------------------------------ one position

    def _watch(
        self, pos: OpenPosition, limits: LossLimits, last: Decimal | None, now: datetime
    ) -> None:
        if last is None:
            return
        key = (pos.bot_id, pos.ref)
        stop = pos.stop or pos.average_price * (1 - limits.stop_loss)
        bare = tradable(pos.uncovered, pos.ref, self._specs) and not pos.entering
        # With no stop working there's nothing to wait for.
        if self._twice(self._breached, key, last < stop) or (bare and last < stop):
            self._cancel_entries(pos.bot_id, pos.ref)
            breach = {"stop": str(stop), "price": str(last), "quantity": str(pos.quantity)}
            self._close(pos, last, now, breach)
        elif self._twice(self._bare, key, bare and last >= stop):
            self._protect(pos, stop, now)

    @staticmethod
    def _twice(counts: dict[Key, int], key: Key, seen: bool) -> bool:
        counts[key] = counts.get(key, 0) + 1 if seen else 0
        return counts[key] >= CHECKS

    def _close(
        self,
        pos: OpenPosition,
        last: Decimal | None,
        now: datetime,
        breach: Mapping[str, str] | None = None,  # the stop that didn't do its job
    ) -> None:
        exits = [o for o in pos.sells if o.request.role is OrderRole.EXIT]
        if last is None:
            self._failed(pos, "no price")
            return
        covered = not tradable(pos.uncovered, pos.ref, self._specs)
        if exits and covered and all(last >= o.request.limit_price for o in exits):
            return  # it can still fill at this price: don't lose its place
        spec = self._specs.get(pos.ref)
        try:
            if spec is None:
                raise OrderBuildError("no trading rules")
            request = build_exit(
                bot_id=pos.bot_id,
                spec=spec,
                quantity=pos.quantity,
                held=pos.quantity,
                last_price=last,
                key=f"loss-{now:%Y%m%dT%H%M%S}",
            )
        except OrderBuildError as exc:
            self._failed(pos, str(exc))
            return
        if self._oms.refused_lately(request):
            self._failed(pos, REFUSED_SMALL)
            return
        if breach is not None:
            payload = {"bot_id": pos.bot_id, "symbol": pos.ref.symbol, **breach}
            self._events.emit("stop_breached", payload)
        order = self._oms.submit(request)
        if order.status is OrderStatus.REJECTED:
            self._failed(pos, order.detail)

    def _protect(self, pos: OpenPosition, stop: Decimal, now: datetime) -> None:
        spec = self._specs.get(pos.ref)
        # Lapsed sells change the key; a refused stop doesn't, so it's retried once a day.
        lapsed = sum(
            1
            for o in self._oms.orders()
            if o.request.bot_id == pos.bot_id
            and o.request.ref == pos.ref
            and o.request.role is not OrderRole.ENTRY
            and o.status is not OrderStatus.REJECTED
        )
        try:
            if spec is None:
                raise OrderBuildError("no trading rules")
            request = build_replacement_stop(
                bot_id=pos.bot_id,
                spec=spec,
                quantity=pos.uncovered,
                stop=stop,
                key=f"{lapsed}|{now:%Y%m%d}|{pos.uncovered}",  # another quantity may be accepted
            )
        except OrderBuildError as exc:
            self._failed(pos, str(exc))
            return
        order = self._oms.submit(request)
        if order.status is OrderStatus.REJECTED:
            self._failed(pos, order.detail)

    def _failed(self, pos: OpenPosition, detail: str) -> None:
        """Tell you once per position and problem, not every minute."""
        key = ((pos.bot_id, pos.ref), detail)
        if key in self._reported:
            return
        self._reported.add(key)
        self._events.emit(
            "loss_guard_failed",
            {"bot_id": pos.bot_id, "symbol": pos.ref.symbol, "detail": detail},
        )


__all__ = ["CHECKS", "UNKNOWN", "InMemoryLossStore", "LossGuard", "LossStore"]
