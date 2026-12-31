from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError, NoResultFound
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from tradex_capital.book import Approval, CapitalBook
from tradex_db.base import Base
from tradex_db.models import OrderRow
from tradex_engine.execution_store import SqlLedgerStore, SqlOrderStore, SqlTransferLog
from tradex_execution.model import Fill, OrderStatus
from tradex_execution.oms import OrderManager
from tradex_execution.simulated import SimulatedBroker
from tradex_execution.state import apply_fill
from tradex_execution.testing import (
    COIN,
    SPECS,
    T0,
    FakeGate,
    RecordingEvents,
    Rig,
    StepClock,
)

D = Decimal


@pytest.fixture
def db() -> Engine:
    engine = create_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return engine


def _rig(db: Engine) -> Rig:
    clock = StepClock()
    broker = SimulatedBroker(clock=clock, cash=D(100_000))
    gate, events, store = FakeGate(), RecordingEvents(), SqlOrderStore(db)
    oms = OrderManager(broker, gate, store, clock, events, specs=SPECS, sleep=lambda s: None)
    return Rig(broker, gate, store, events, clock, oms, [])  # type: ignore[arg-type]


def test_orders_and_fills_roundtrip_and_survive_a_restart(db: Engine) -> None:
    rig = _rig(db)
    store = SqlOrderStore(db)
    req = rig.entry("1", "50000", ref=COIN, stop="48000")
    rig.oms.submit(req)
    saved = store.get(req.client_order_id)
    assert saved is not None
    assert saved.request == req
    assert saved.status is OrderStatus.ACCEPTED
    assert [o.client_order_id for o in store.open_orders()] == [req.client_order_id]
    # restart: a fresh OMS over the same database picks the order up and settles it
    rig.broker.set_price("BTC/USD", D(49000))
    fresh = OrderManager(
        rig.broker,
        rig.gate,
        SqlOrderStore(db),
        rig.clock,
        rig.events,
        specs=SPECS,
        sleep=lambda s: None,
    )
    fresh.sync()
    done = store.get(req.client_order_id)
    assert done is not None
    assert done.status is OrderStatus.FILLED
    assert done.filled_quantity == D(1)
    assert done.notional_filled == D(50000)
    assert done.fill_ids == frozenset({"sim-1-f1"})
    assert rig.gate.committed == ["r1"]
    assert fresh.positions() == {"BTC/USD": D(1)}
    stops = [o for o in store.orders() if o.client_order_id != req.client_order_id]
    assert len(stops) == 1  # the OMS-placed protective stop, persisted
    assert store.get("missing") is None


def test_a_fill_is_stored_once_and_ids_are_unique(db: Engine) -> None:
    rig = _rig(db)
    store = SqlOrderStore(db)
    req = rig.entry()
    rig.oms.submit(req)
    fill = Fill("f1", req.client_order_id, D(1), D(100), D(0), T0)
    store.add_fill(fill)
    store.add_fill(fill)
    got = store.get(req.client_order_id)
    assert got is not None
    assert got.fill_ids == frozenset({"f1"})
    with pytest.raises(IntegrityError), Session(db) as s, s.begin():
        s.add(
            OrderRow(
                client_order_id=req.client_order_id,
                bot_id="b",
                symbol="X",
                venue="v",
                asset_class="equity",
                side="buy",
                role="entry",
                order_type="limit",
                quantity=D(1),
                limit_price=D(1),
                status="new",
                filled_quantity=D(0),
                notional_filled=D(0),
                fees=D(0),
                detail="",
                created_at=T0,
                updated_at=T0,
            )
        )


def test_capital_ledger_is_appended_and_rebuilt(db: Engine) -> None:
    ledger_store = SqlLedgerStore(db)
    book = CapitalBook("alpaca", "USD")
    book.deposit(D(1000), T0, "first deposit")
    book.approve_to_trading(D(600), T0, Approval("me", reauthenticated=True))
    assert ledger_store.save_new(book.ledger, "alpaca") == 2
    assert ledger_store.save_new(book.ledger, "alpaca") == 0
    book.withdrawal(D(500), T0 + timedelta(days=1), "detected at broker")
    assert ledger_store.save_new(book.ledger, "alpaca") == 1
    assert ledger_store.last_seq("alpaca") == 3
    rebuilt = CapitalBook("alpaca", "USD", ledger=ledger_store.load("alpaca"))
    assert rebuilt.balances() == book.balances()
    assert rebuilt.trading_capital == D(500)
    groups = list(rebuilt.ledger)
    assert groups[0].memo == "first deposit"
    assert groups[1].approved_by == "me"
    assert len(ledger_store.load("kraken")) == 0


def test_transfer_log(db: Engine) -> None:
    log = SqlTransferLog(db)
    log.record("alpaca", D(-50), "USD", T0, "reconciliation")
    log.record("kraken", D(5), "USD", T0, "x")
    assert log.all("alpaca") == [(D(-50), "USD", T0)]


def _bought(db: Engine) -> tuple[SqlOrderStore, str]:
    """0.000391988 BTC in two fills, no fee booked yet."""
    rig, store = _rig(db), SqlOrderStore(db)
    req = rig.entry("0.000391988", "51023.54", ref=COIN, stop="50001.51")
    rig.oms.submit(req)
    order = store.get(req.client_order_id)
    assert order is not None
    for n, quantity in (("f1", "0.0003"), ("f2", "0.000091988")):
        fill = Fill(n, req.client_order_id, D(quantity), D("51023.54"), D(0), T0)
        order = apply_fill(order, fill)
        store.put(order)
        store.add_fill(fill)
    return store, req.client_order_id


def test_a_coin_fee_is_stored_exactly_on_the_order_and_its_fills(db: Engine) -> None:
    store, cid = _bought(db)
    order = store.get(cid)
    assert order is not None
    assert [f.fee_quantity for f in store.fills_of(cid)] == [D(0), D(0)]
    assert store.fills_of("other") == []
    shares = {"f1": D("0.00000075"), "f2": D("0.00000023")}
    store.book_fee(replace(order, fee_quantity=D("0.00000098"), fee_settled=True), shares)
    booked = store.get(cid)
    assert booked is not None
    assert booked.held_quantity == D("0.000391008")
    assert (order.fee_settled, booked.fee_settled) == (False, True)
    assert {f.fill_id: f.fee_quantity for f in store.fills_of(cid)} == shares


def test_a_coin_fee_is_booked_completely_or_not_at_all(db: Engine) -> None:
    store, cid = _bought(db)
    order = store.get(cid)
    assert order is not None
    with pytest.raises(NoResultFound):
        store.book_fee(
            replace(order, fee_quantity=D("0.00000098"), fee_settled=True),
            {"f1": D("0.00000075"), "missing": D("0.00000023")},
        )
    assert store.get(cid) == order
    assert [f.fee_quantity for f in store.fills_of(cid)] == [D(0), D(0)]
