"""Test doubles for execution: a recording gate and event sink, factories."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from tradex_core.market import AssetClass, InstrumentRef, InstrumentSpec
from tradex_execution.model import OrderRequest, OrderRole, OrderType, Side
from tradex_execution.oms import InMemoryOrderStore, OrderManager
from tradex_execution.orders import client_order_id
from tradex_execution.simulated import SimulatedBroker

T0 = datetime(2026, 12, 7, 15, tzinfo=UTC)
STOCK = InstrumentRef("AAPL", "alpaca", AssetClass.EQUITY)
COIN = InstrumentRef("BTC/USD", "alpaca", AssetClass.CRYPTO)
SPECS = {
    STOCK: InstrumentSpec(STOCK, "USD", Decimal("0.01"), Decimal(1), None),
    COIN: InstrumentSpec(COIN, "USD", Decimal("0.01"), Decimal("0.0001"), None),
}

# Alpaca's real steps for BTC (spec 020): where a mistake of 0.0000001 BTC shows.
FINE_SPECS = {
    STOCK: SPECS[STOCK],
    COIN: InstrumentSpec(COIN, "USD", Decimal("0.01"), Decimal("0.000000001"), None),
}


@dataclass
class RecordingEvents:
    events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    def emit(self, kind: str, payload: Mapping[str, Any]) -> None:
        self.events.append((kind, dict(payload)))

    def kinds(self) -> list[str]:
        return [k for k, _ in self.events]


@dataclass
class FakeGate:
    """Records what the OMS tells the risk gate. ``open`` = reservations not yet resolved."""

    open: set[str] = field(default_factory=set)
    committed: list[str] = field(default_factory=list)
    released: list[str] = field(default_factory=list)
    errors: int = 0
    successes: int = 0
    halts: list[str] = field(default_factory=list)

    def commit(self, reservation_id: str) -> bool:
        if reservation_id not in self.open:
            return False
        self.open.discard(reservation_id)
        self.committed.append(reservation_id)
        return True

    def release(self, reservation_id: str) -> bool:
        if reservation_id not in self.open:
            return False
        self.open.discard(reservation_id)
        self.released.append(reservation_id)
        return True

    def record_error(self) -> bool:
        self.errors += 1
        return False

    def record_success(self) -> None:
        self.successes += 1

    def halt_reconciliation(self, detail: str) -> None:
        self.halts.append(detail)


class StepClock:
    """A clock tests move by hand (aware UTC)."""

    def __init__(self, start: datetime = T0) -> None:
        self.at = start

    def now(self) -> datetime:
        return self.at

    def __call__(self) -> datetime:
        return self.at


@dataclass
class Rig:
    broker: SimulatedBroker
    gate: FakeGate
    store: InMemoryOrderStore
    events: RecordingEvents
    clock: StepClock
    oms: OrderManager
    slept: list[float]

    def entry(
        self,
        qty: str = "10",
        limit: str = "100",
        *,
        ref: InstrumentRef = STOCK,
        stop: str | None = "95",
        key: str = "r1",
        bot: str = "b1",
    ) -> OrderRequest:
        self.gate.open.add(key)
        return OrderRequest(
            client_order_id=client_order_id(bot, str(ref), "entry", key),
            bot_id=bot,
            ref=ref,
            side=Side.BUY,
            role=OrderRole.ENTRY,
            order_type=OrderType.LIMIT,
            quantity=Decimal(qty),
            limit_price=Decimal(limit),
            attach_stop=Decimal(stop) if stop else None,
            reservation_id=key,
        )

    def exit(
        self, qty: str, limit: str = "100", *, ref: InstrumentRef = STOCK, key: str = "x1"
    ) -> OrderRequest:
        return OrderRequest(
            client_order_id=client_order_id("b1", str(ref), "exit", key),
            bot_id="b1",
            ref=ref,
            side=Side.SELL,
            role=OrderRole.EXIT,
            order_type=OrderType.LIMIT,
            quantity=Decimal(qty),
            limit_price=Decimal(limit),
        )


def make_rig(
    cash: Decimal = Decimal(100_000),
    *,
    specs: Mapping[InstrumentRef, InstrumentSpec] = SPECS,
    coin_fee_rate: Decimal = Decimal(0),
    coin_fees_enabled: bool = True,
) -> Rig:
    """An OMS on a simulated broker holding ``cash``, with recording doubles around it."""
    clock, gate, store, events = StepClock(), FakeGate(), InMemoryOrderStore(), RecordingEvents()
    broker = SimulatedBroker(clock=clock, cash=cash, coin_fee_rate=coin_fee_rate)
    slept: list[float] = []
    oms = OrderManager(
        broker,
        gate,
        store,
        clock,
        events,
        specs=specs,
        sleep=slept.append,
        attempts=3,
        coin_fees_enabled=coin_fees_enabled,
    )
    return Rig(broker, gate, store, events, clock, oms, slept)
