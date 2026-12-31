"""Property tests (spec 008): random event sequences against the OMS + simulated broker.

Invariants, after every step:
- filled never exceeds ordered, and no position ever goes negative (long-only);
- the OMS never sends a submit for a client id the broker already holds (a resubmit only
  happens after a query proved the first attempt never arrived);
- a finished entry never leaves its reservation open, an unfilled one is released (never
  committed), and no reservation is resolved twice.
"""

import ast
import contextlib
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

from hypothesis import example, given, settings
from hypothesis import strategies as st

from tradex_core.market import InstrumentRef
from tradex_execution.broker import BrokerUnavailableError
from tradex_execution.model import TERMINAL, OrderRequest, OrderRole, OrderStatus
from tradex_execution.oms import DuplicateOrderError, InMemoryOrderStore, OrderManager
from tradex_execution.simulated import SimulatedBroker
from tradex_execution.testing import (
    COIN,
    SPECS,
    STOCK,
    FakeGate,
    RecordingEvents,
    Rig,
    StepClock,
)

D = Decimal
SRC = Path(__file__).parents[1] / "src" / "tradex_execution"
REFS = {"AAPL": STOCK, "BTC/USD": COIN}

event = st.one_of(
    st.tuples(st.just("entry"), st.sampled_from(["b1", "b2"]), st.sampled_from([STOCK, COIN])),
    st.tuples(st.just("price"), st.sampled_from(["AAPL", "BTC/USD"]), st.integers(90, 110)),
    st.tuples(st.just("partial"), st.sampled_from([None, "0.3", "2"])),
    st.tuples(st.just("cancel"), st.integers(0, 10)),
    st.tuples(st.just("expire"), st.integers(0, 10)),
    st.tuples(st.just("resubmit"), st.integers(0, 10)),
    st.tuples(st.just("fail"), st.integers(1, 3)),
    st.tuples(st.just("lose")),
    st.tuples(st.just("exit"), st.sampled_from(["AAPL", "BTC/USD"])),
    st.tuples(st.just("sync")),
)


class Harness:
    def __init__(self) -> None:
        self.clock = StepClock()
        self.broker = SimulatedBroker(clock=self.clock, cash=D(10_000_000))
        self.gate = FakeGate()
        self.store = InMemoryOrderStore()
        self.oms = OrderManager(
            self.broker,
            self.gate,
            self.store,
            self.clock,
            RecordingEvents(),
            specs=SPECS,
            sleep=lambda s: None,
        )
        self.rig = Rig(
            self.broker, self.gate, self.store, RecordingEvents(), self.clock, self.oms, []
        )
        self.reserved: set[str] = set()
        self.dup_submits: list[str] = []  # client ids submitted while the broker already had them
        real_submit = self.broker.submit

        def watched_submit(request: OrderRequest) -> Any:
            if request.client_order_id in self.broker._orders:
                self.dup_submits.append(request.client_order_id)
            return real_submit(request)

        self.broker.submit = watched_submit  # type: ignore[method-assign]
        self.n = 0

    def apply(self, ev: tuple[Any, ...]) -> None:
        self.n += 1
        handler: Callable[..., None] = getattr(self, f"on_{ev[0]}")
        handler(*ev[1:])

    def _pick(self, i: int) -> str | None:
        cids = [o.client_order_id for o in self.store.orders()]
        return cids[i % len(cids)] if cids else None

    def on_entry(self, bot: str, ref: InstrumentRef) -> None:
        key = f"r{self.n}"
        self.reserved.add(key)
        qty = "10" if ref is STOCK else "1"
        req = self.rig.entry(qty, "100", ref=ref, stop="95", key=key, bot=bot)
        with contextlib.suppress(DuplicateOrderError):
            self.oms.submit(req)

    def on_price(self, symbol: str, price: int) -> None:
        self.broker.set_price(symbol, D(price))

    def on_partial(self, cap: str | None) -> None:
        self.broker.max_fill = None if cap is None else D(cap)

    def on_cancel(self, i: int) -> None:
        cid = self._pick(i)
        if cid is not None:
            self.oms.cancel(cid)

    def on_expire(self, i: int) -> None:
        cid = self._pick(i)
        held = self.broker._orders.get(cid) if cid else None
        if cid is not None and held is not None and held.status not in TERMINAL:
            self.broker.expire(cid)

    def on_resubmit(self, i: int) -> None:
        cid = self._pick(i)
        existing = self.store.get(cid) if cid else None
        if existing is not None:
            assert self.oms.submit(existing.request) == existing

    def on_fail(self, times: int) -> None:
        self.broker.fail_next.extend(BrokerUnavailableError("x") for _ in range(times))

    def on_lose(self) -> None:
        self.broker.lose_response = True

    def on_exit(self, symbol: str) -> None:
        held = self.oms.positions().get(symbol, D(0))
        if held > 0:
            self.oms.submit(self.rig.exit(str(held), "90", ref=REFS[symbol], key=f"x{self.n}"))

    def on_sync(self) -> None:
        self.clock.at = self.clock.at.replace(minute=(self.clock.at.minute + 1) % 60)
        self.oms.sync()

    def check(self) -> None:
        gate = self.gate
        assert self.dup_submits == [], "submitted a client id the broker already had"
        for order in self.store.orders():
            assert order.filled_quantity <= order.request.quantity
            res = order.request.reservation_id
            if order.request.role is OrderRole.ENTRY and order.status in TERMINAL and res:
                assert res not in gate.open, "a finished entry left its reservation open"
                if order.status is not OrderStatus.FILLED:
                    assert res in gate.released  # never committed for an unfilled order
        resolved = gate.committed + gate.released
        assert len(resolved) == len(set(resolved)), "a reservation was resolved twice"
        assert all(q >= 0 for q in self.broker._positions.values())  # no call: keeps failures


@settings(max_examples=150, deadline=None)
@given(st.lists(event, max_size=30))
@example(  # b1 sold b2's coin while b2's stop was working
    [
        ("entry", "b2", COIN),
        ("price", "BTC/USD", 90),
        ("sync",),
        ("exit", "BTC/USD"),
        ("price", "BTC/USD", 95),
    ]
)
def test_random_event_sequences_keep_the_books_sound(events: list[tuple[Any, ...]]) -> None:
    h = Harness()
    for ev in events:
        h.apply(ev)
        h.check()
    h.broker.fail_next.clear()
    h.clock.at = h.clock.at.replace(hour=h.clock.at.hour + 1)
    h.oms.sync()
    h.check()
    assert set(h.gate.committed) | set(h.gate.released) | h.gate.open == h.reserved


def test_no_floats_in_the_package() -> None:
    """Money is Decimal-only (doc 10 §2a): no float() conversions anywhere in the package.

    Float literals are allowed: they are durations (timeouts, backoff), never amounts.
    """
    offenders = [
        f"{path.name}:{node.lineno}"
        for path in SRC.glob("*.py")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "float"
    ]
    assert offenders == []
