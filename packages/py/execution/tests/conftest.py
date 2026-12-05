"""Shared OMS fixture: simulated broker, recording gate and events, step clock."""

from decimal import Decimal

import pytest

from tradex_execution.oms import InMemoryOrderStore, OrderManager
from tradex_execution.simulated import SimulatedBroker
from tradex_execution.testing import SPECS, FakeGate, RecordingEvents, Rig, StepClock


@pytest.fixture
def rig() -> Rig:
    clock = StepClock()
    broker = SimulatedBroker(clock=clock, cash=Decimal(100_000))
    gate = FakeGate()
    store = InMemoryOrderStore()
    events = RecordingEvents()
    slept: list[float] = []
    oms = OrderManager(
        broker, gate, store, clock, events, specs=SPECS, sleep=slept.append, attempts=3
    )
    return Rig(broker, gate, store, events, clock, oms, slept)
