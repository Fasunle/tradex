"""``PaperTest``: one small paper trade through the real order path (spec 016, money path).

    approval → buying → protecting → selling → done | failed | stuck

It proves that a proposal, your approval, the buy, the stop loss and the sell all work, without
waiting for a strategy to give a signal. The orders belong to the reserved bot ``test:trade``, so
they never mix with your bots' positions, loss limits or results. That bot is in the risk gate
only while a test is active, so every account limit applies to it.

``advance`` moves it along as far as the orders allow and is safe to repeat: the state is stored
and every order has a deterministic id, so a restart carries on where it was. Paper mode only.
"""

from __future__ import annotations

import contextlib
import enum
import threading
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, ClassVar, Final

from tradex_core.clock import Clock
from tradex_core.market import AssetClass, InstrumentRef, InstrumentSpec
from tradex_db.paper_test import SNAPSHOT_KEY, TEST_BOT
from tradex_db.snapshot_store import SqlSnapshotStore
from tradex_execution.broker import Broker, BrokerError
from tradex_execution.loss_guard import LossGuard
from tradex_execution.model import Order, OrderRole, OrderStatus, Side
from tradex_execution.oms import EventSink, OrderManager
from tradex_execution.orders import SMALL_ORDER, OrderBuildError, build_exit, tradable
from tradex_orchestrator.approvals import ApprovalQueue, ProposalStatus
from tradex_orchestrator.cycle import MarketView
from tradex_orchestrator.snapshot import holdings
from tradex_risk.bots import Bot, BotConfigError
from tradex_risk.gate import RiskGate
from tradex_risk.limits import LossLimits
from tradex_risk.model import Intent, Proposal

SIZE: Final = Decimal(20)  # dollars
STOP: Final = Decimal("0.02")
# The size, not the risk per trade, decides the quantity: 2% of $20 at a 2% stop is $20.
LIMITS: Final = LossLimits(
    stop_loss=STOP, risk_per_trade=STOP, daily_loss=Decimal("0.05"), max_loss=Decimal("0.30")
)
PREFERRED: Final = ("BTC/USD", "ETH/USD", "SOL/USD")
FILL_WAIT: Final = timedelta(minutes=5)
STOP_WAIT: Final = timedelta(minutes=2)
SELL_WAIT: Final = timedelta(minutes=1)
MAX_SELLS: Final = 5
_ZERO: Final = Decimal(0)


class PaperTestError(ValueError):
    """The test can't start; the message is shown to you."""


class Stage(enum.StrEnum):
    APPROVAL = "approval"
    BUYING = "buying"
    PROTECTING = "protecting"
    SELLING = "selling"
    DONE = "done"
    FAILED = "failed"
    STUCK = "stuck"  # couldn't sell: still watched by the loss guard, starts again on request


FINISHED: Final = frozenset({Stage.DONE, Stage.FAILED})


@dataclass(frozen=True, slots=True)
class Step:
    at: str
    text: str
    ok: bool = True


@dataclass(frozen=True, slots=True)
class State:
    id: str
    bot_id: str  # the bot whose page started it
    symbol: str
    proposal_id: str
    started_at: datetime
    stage: Stage
    since: datetime  # when this stage, or the latest sell, started
    steps: tuple[Step, ...] = ()
    sells: int = 0

    @property
    def active(self) -> bool:
        return self.stage not in FINISHED


def _state(payload: Mapping[str, Any]) -> State:
    return State(
        id=payload["id"],
        bot_id=payload["bot_id"],
        symbol=payload["symbol"],
        proposal_id=payload["proposal_id"],
        started_at=datetime.fromisoformat(payload["started_at"]),
        stage=Stage(payload["stage"]),
        since=datetime.fromisoformat(payload["since"]),
        steps=tuple(Step(**s) for s in payload["steps"]),
        sells=payload["sells"],
    )


def pick_coin(
    specs: Mapping[InstrumentRef, InstrumentSpec],
    orders: Iterable[Order],
    at_broker: Mapping[str, Decimal],
) -> InstrumentRef | None:
    """A coin nobody holds or trades: the broker nets positions per coin, so sharing one could
    disturb a bot. A remainder too small to sell doesn't count."""
    busy = {o.request.ref.symbol for o in orders if o.is_open}
    free = [
        r
        for r in specs
        if r.asset_class is AssetClass.CRYPTO
        and r.symbol not in busy
        and not tradable(at_broker.get(r.symbol, _ZERO), r, specs)
    ]
    rank = {symbol: i for i, symbol in enumerate(PREFERRED)}
    return min(free, key=lambda r: (rank.get(r.symbol, len(rank)), r.symbol), default=None)


@dataclass
class PaperTest:
    gate: RiskGate
    oms: OrderManager
    queue: ApprovalQueue
    losses: LossGuard
    broker: Broker
    view: MarketView
    specs: Mapping[InstrumentRef, InstrumentSpec]
    snapshots: SqlSnapshotStore
    clock: Clock
    events: EventSink
    paper: bool
    new_id: Callable[[], str] = lambda: uuid.uuid4().hex[:12]
    _state: State | None = field(default=None, init=False)
    _lock: threading.RLock = field(default_factory=threading.RLock, init=False)

    # ------------------------------------------------------------------ start

    @property
    def bot(self) -> Bot | None:
        """The bot the loss guard must watch; None unless a test is active."""
        return _bot() if self.active else None

    @property
    def active(self) -> bool:
        return self._state is not None and self._state.active

    def restore(self) -> None:
        """At start-up: carry on with a test the restart interrupted."""
        with self._lock:
            stored = self.snapshots.get(SNAPSHOT_KEY)
            self._state = None if stored is None else _state(stored.payload)
            state = self._state
            if state is not None and state.stage is Stage.FAILED and self._left(state) > 0:
                # A failed test isn't watched, so what it still holds would have no stop.
                text = f"This test still holds {_plain(self._left(state))} {state.symbol}"
                self._move(state, Stage.STUCK, text, ok=False)
            if self.active:
                # Without free capital it can't buy any more, but it can still sell.
                with contextlib.suppress(BotConfigError):
                    self.gate.upsert_bot(_bot())

    def start(self, bot_id: str) -> dict[str, Any]:
        with self._lock:
            if not self.paper:
                raise PaperTestError("test trades only run with paper money")
            state = self._state
            if state is not None and state.stage is Stage.STUCK:
                self._move(state, Stage.SELLING, "Trying to sell again", sells=0)
                return self._summary()
            if self.active:
                raise PaperTestError("a test trade is already running")
            if left := self._sellable(self._all_orders()):
                raise PaperTestError(
                    f"our records still show {_plain(left)} of a coin from an earlier test; "
                    "that must be fixed first"
                )
            try:
                self.gate.upsert_bot(_bot())
            except BotConfigError as exc:
                raise PaperTestError(
                    f"a test needs ${SIZE} of trading capital that no bot is using"
                ) from exc
            try:
                self.losses.check([_bot()])
                self._propose(bot_id)
            except Exception:
                self._leave_gate()
                raise
            return self._summary()

    def _propose(self, bot_id: str) -> None:
        try:
            held = self.broker.positions()
        except BrokerError as exc:
            raise PaperTestError(f"the broker can't be reached: {exc}") from exc
        ref = pick_coin(self.specs, self.oms.orders(), held)
        if ref is None:
            raise PaperTestError("every coin is held or being traded by a bot; try again later")
        market = self.view.market(ref)
        price = market.last_price
        decision = self.gate.evaluate_and_reserve(
            Proposal(TEST_BOT, ref, Intent.ENTRY, price, stop=price * (1 - STOP)),
            self.view.portfolio(),
            market,
        )
        if not decision.approved or decision.reservation_id is None:
            raise PaperTestError(f"the risk checks refused it: {decision.reason}")
        if decision.quantity * price < SMALL_ORDER:
            self.gate.release(decision.reservation_id)
            size = (decision.quantity * price).quantize(Decimal("0.01"))
            raise PaperTestError(
                f"your risk limits allow only ${size} of {ref.symbol}; a test needs ${SMALL_ORDER}"
            )
        item = self.queue.enqueue(
            decision,
            bot_id=TEST_BOT,
            ref=ref,
            entry_price=price,
            reason="Test trade: buys a little, checks the stop loss, then sells. Paper money.",
        )
        now = self.clock.now()
        state = State(self.new_id(), bot_id, ref.symbol, item.id, now, Stage.APPROVAL, now)
        self._move(state, Stage.APPROVAL, f"Proposal for {ref.symbol} is waiting for your approval")

    # ------------------------------------------------------------------ advance

    def advance(self) -> bool:
        """Move on as far as the orders allow. True if anything changed. Call after a sync."""
        with self._lock:
            before = self._state
            while self.active:
                state = self._current()
                self._handlers[state.stage](self, state)
                if self._state is state:
                    break
            return self._state is not before

    def _current(self) -> State:
        if self._state is None:  # callers check first; this narrows the type
            raise RuntimeError("no test trade")
        return self._state

    def _approval(self, state: State) -> None:
        item = self.queue.get(state.proposal_id)
        if item is not None and item.status is ProposalStatus.PENDING:
            return
        if item is not None and item.status is ProposalStatus.APPROVED:
            self._move(state, Stage.BUYING, "You approved it; the buy order was sent")
            return
        why = "the proposal is gone" if item is None else f"{item.status}: {item.detail}"
        self._move(state, Stage.FAILED, f"Nothing was bought: {why}", ok=False)

    def _buying(self, state: State) -> None:
        late = self.clock.now() - state.since >= FILL_WAIT
        entry = next((o for o in self._orders(state) if o.request.role is OrderRole.ENTRY), None)
        if entry is None:
            if late:
                self._move(state, Stage.FAILED, "The buy order never went out", ok=False)
            return
        if entry.is_open:
            if late:
                self.oms.cancel(entry.client_order_id)
            return
        if entry.average_price is not None:
            quantity = _plain(entry.held_quantity)
            text = f"Bought {quantity} {state.symbol} at {entry.average_price:.2f}"
            self._move(state, Stage.PROTECTING, text)
        elif self._at_broker(entry.request.ref) == 0:  # else a fill is still to be booked
            why = entry.detail or "it wasn't filled in time"
            self._move(state, Stage.FAILED, f"Nothing was bought: {why}", ok=False)

    def _protecting(self, state: State) -> None:
        orders = self._orders(state)
        stops = [o for o in orders if o.request.role is OrderRole.STOP]
        working = next((o for o in stops if o.status in _AT_BROKER), None)
        if working is not None:
            level = _plain(working.request.stop_price or _ZERO)
            self._move(state, Stage.SELLING, f"The stop loss is working at {level}")
        elif self._sellable(orders) <= 0:
            self._move(state, Stage.SELLING, "The position closed before the stop was seen")
        elif refused := next((o for o in stops if o.status is OrderStatus.REJECTED), None):
            text = f"The stop loss was refused: {refused.detail}"
            self._move(state, Stage.SELLING, text, ok=False)
        elif self.clock.now() - state.since >= STOP_WAIT:
            self._move(state, Stage.SELLING, "No stop loss was placed in time", ok=False)

    def _selling(self, state: State) -> None:
        now = self.clock.now()
        orders = self._orders(state)
        held = self._sellable(orders)
        if held <= 0:
            self._finish(state, orders)
            return
        waited = now - state.since >= SELL_WAIT
        if state.sells and not waited:
            return  # give the last sell its time
        ref = orders[0].request.ref
        # Never more than the account holds, whatever our records say.
        there = self._at_broker(ref)
        quantity = held if there is None else min(held, there)
        if not tradable(quantity, ref, self.specs):
            if not waited or any(o.is_open for o in orders):
                return  # the account and our records don't change at the same moment
            # Not finished: the loss guard must keep watching what our records say we hold.
            text = (
                f"Our records show {_plain(held)} {state.symbol}, but the account shows "
                f"{_plain(quantity)}. Check the account; new buys stop until they match"
            )
            self._move(state, Stage.STUCK, text, ok=False)
            return
        if state.sells >= MAX_SELLS:
            self._move(state, Stage.STUCK, f"Couldn't sell after {MAX_SELLS} tries", ok=False)
            return
        problem = self._sell(state, ref, quantity)
        text = f"Sell order {state.sells + 1} " + (f"failed: {problem}" if problem else "sent")
        self._move(state, Stage.SELLING, text, ok=problem is None, sells=state.sells + 1)

    def _sell(self, state: State, ref: InstrumentRef, quantity: Decimal) -> str | None:
        """Send one sell order; why it failed, or None."""
        try:
            order = self.oms.submit(
                build_exit(
                    bot_id=TEST_BOT,
                    spec=self.specs[ref],
                    quantity=quantity,
                    held=quantity,
                    last_price=self.view.market(ref).last_price,
                    key=f"{state.id}-{len(state.steps)}",  # the same after a restart
                )
            )
        except (OrderBuildError, LookupError) as exc:
            return str(exc)
        return order.detail if order.status is OrderStatus.REJECTED else None

    def _finish(self, state: State, orders: list[Order]) -> None:
        working = [o for o in orders if o.is_open]
        for order in working:  # e.g. a stop that would sell what we no longer hold
            self.oms.cancel(order.client_order_id)
        if working:
            return  # done only once the broker confirms that nothing is left
        cost = sum(
            (o.notional_filled if o.request.side is Side.BUY else -o.notional_filled)
            for o in orders
        )
        change = f"cost ${cost:.2f}" if cost >= 0 else f"made ${-cost:.2f}"
        result = f"Everything is sold. The test {change} before fees"
        ok = all(s.ok for s in state.steps)
        self._move(state, Stage.DONE if ok else Stage.FAILED, result)

    def _stuck(self, state: State) -> None:
        orders = self._orders(state)
        if self._sellable(orders) <= 0:  # the loss guard or a Halt closed it
            self._finish(state, orders)

    # ------------------------------------------------------------------ helpers

    _handlers: ClassVar[Mapping[Stage, Callable[[PaperTest, State], None]]] = {
        Stage.APPROVAL: _approval,
        Stage.BUYING: _buying,
        Stage.PROTECTING: _protecting,
        Stage.SELLING: _selling,
        Stage.STUCK: _stuck,
    }

    def _orders(self, state: State) -> list[Order]:
        """This test's orders (the reserved bot also owns those of earlier tests)."""
        return [o for o in self._all_orders() if o.created_at >= state.started_at]

    def _all_orders(self) -> list[Order]:
        return [o for o in self.oms.orders() if o.request.bot_id == TEST_BOT]

    def _left(self, state: State) -> Decimal:
        return self._sellable(self._orders(state))

    def _sellable(self, orders: Iterable[Order]) -> Decimal:
        """What these orders still hold, without remainders too small for the broker to trade."""
        held = holdings(orders).items()
        return (
            sum(
                (q if (spec := self.specs.get(ref)) is None else spec.sellable(q))
                for (_, ref), q in held
                if q > 0
            )
            or _ZERO
        )

    def _at_broker(self, ref: InstrumentRef) -> Decimal | None:
        """What the account holds of the coin; None if the broker can't say."""
        try:
            return self.broker.positions().get(ref.symbol, _ZERO)
        except BrokerError:
            return None

    def _move(
        self, state: State, stage: Stage, text: str, *, ok: bool = True, sells: int | None = None
    ) -> None:
        now = self.clock.now()
        self._state = replace(
            state,
            stage=stage,
            since=now,
            steps=(*state.steps, Step(now.isoformat(), text, ok)),
            sells=state.sells if sells is None else sells,
        )
        self.snapshots.put(SNAPSHOT_KEY, asdict(self._state), now)
        if stage in FINISHED:
            self._leave_gate()
        self.events.emit(
            "test_trade", {"bot_id": state.bot_id, "stage": stage.value, "ok": ok, "detail": text}
        )

    def _leave_gate(self) -> None:
        if self.gate.bot(TEST_BOT) is not None:
            self.gate.remove_bot(TEST_BOT)
        self.losses.forget(TEST_BOT)

    def _summary(self) -> dict[str, Any]:
        state = self._current()
        return {
            "symbol": state.symbol,
            "stage": state.stage.value,
            "proposal_id": state.proposal_id,
        }


_AT_BROKER = frozenset({OrderStatus.ACCEPTED, OrderStatus.PARTIALLY_FILLED, OrderStatus.FILLED})


def _bot() -> Bot:
    return Bot(TEST_BOT, "test_trade", frozenset({AssetClass.CRYPTO}), SIZE, 1, limits=LIMITS)


def _plain(quantity: Decimal) -> str:
    return f"{quantity.normalize():f}"


__all__ = ["LIMITS", "SIZE", "PaperTest", "PaperTestError", "Stage", "State", "Step", "pick_coin"]
