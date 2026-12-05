from decimal import Decimal

import pytest

from tradex_execution.broker import BrokerUnavailableError, OrderRejectedError
from tradex_execution.model import OrderRequest, OrderRole, OrderStatus, OrderType, Side
from tradex_execution.simulated import SimulatedBroker
from tradex_execution.testing import STOCK, T0, Rig

D = Decimal


def test_submit_dedupes_and_refuses_shorts_and_overspending(rig: Rig) -> None:
    b = rig.broker
    first = b.submit(rig.entry())
    assert b.submit(rig.entry()) == first
    with pytest.raises(OrderRejectedError, match="no shorting"):
        b.submit(rig.exit("1"))
    with pytest.raises(OrderRejectedError, match="buying power"):
        b.submit(rig.entry("10000", key="big", bot="b9"))


def test_cancel_get_open_orders_account_and_failures(rig: Rig) -> None:
    b = rig.broker
    r = rig.entry()
    b.submit(r)
    assert [o.client_order_id for o in b.open_orders()] == [r.client_order_id]
    b.cancel(r.client_order_id)
    b.cancel(r.client_order_id)  # already terminal
    b.cancel("missing")
    assert b.get_order(r.client_order_id).status is OrderStatus.CANCELED  # type: ignore[union-attr]
    assert b.get_order("missing") is None
    assert b.open_orders() == []
    b.force_position("AAPL", D(2))
    b.set_price("AAPL", D(150))
    b.deposit(D(5))
    acct = b.account()
    assert acct.cash == D(100_005)
    assert acct.equity == D(100_305)
    assert b.key_permissions().can_withdraw is False
    b.fail_next.append(BrokerUnavailableError("x"))
    with pytest.raises(BrokerUnavailableError):
        b.positions()


def test_stop_limit_triggers_then_needs_its_limit_and_fees_are_charged(rig: Rig) -> None:
    b = SimulatedBroker(clock=lambda: T0, cash=D(100_000), fee_rate=D("0.001"))
    entry = rig.entry(stop=None)
    b.submit(entry)
    b.set_price("AAPL", D(101))  # above the buy limit: no fill
    b.set_price("MSFT", D(1))  # other symbol: ignored
    assert b.positions() == {}
    b.set_price("AAPL", D(100))
    assert b.positions() == {"AAPL": D(10)}
    assert b.cash == D(100_000) - D(1000) - D(1)
    stop = b.submit(_stop(entry.client_order_id))
    b.set_price("AAPL", D(97))  # above the stop: not triggered
    assert b.get_order(stop.client_order_id).status is OrderStatus.ACCEPTED  # type: ignore[union-attr]
    b.set_price("AAPL", D(94))  # triggered, but below the 95 limit: waits
    assert b.positions() == {"AAPL": D(10)}
    b.set_price("AAPL", D(95))
    assert b.positions() == {}


def _stop(entry_cid: str) -> OrderRequest:
    return OrderRequest(
        client_order_id=entry_cid + "-stop",
        bot_id="b1",
        ref=STOCK,
        side=Side.SELL,
        role=OrderRole.STOP,
        order_type=OrderType.STOP_LIMIT,
        quantity=D(10),
        limit_price=D(95),
        stop_price=D(96),
    )
