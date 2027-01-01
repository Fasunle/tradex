from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from tradex_execution.model import (
    Fill,
    Order,
    OrderRequest,
    OrderRole,
    OrderStatus,
    OrderType,
    Side,
)
from tradex_execution.state import (
    IllegalTransitionError,
    OverfillError,
    apply_fill,
    is_stale,
    transition,
)
from tradex_execution.testing import STOCK, T0

D = Decimal


def req(**kw: object) -> OrderRequest:
    base: dict[str, object] = {
        "client_order_id": "c1",
        "bot_id": "b1",
        "ref": STOCK,
        "side": Side.BUY,
        "role": OrderRole.ENTRY,
        "order_type": OrderType.LIMIT,
        "quantity": D(10),
        "limit_price": D(100),
        "reservation_id": "r1",
    }
    base.update(kw)
    return OrderRequest(**base)  # type: ignore[arg-type]


def order(status: OrderStatus = OrderStatus.ACCEPTED, **kw: object) -> Order:
    return Order(req(), status, T0, T0, **kw)  # type: ignore[arg-type]


def fill(fid: str = "f1", qty: str = "4", price: str = "100", cid: str = "c1") -> Fill:
    return Fill(fid, cid, D(qty), D(price), D("0.1"), T0 + timedelta(seconds=1))


@pytest.mark.parametrize(
    ("kw", "match"),
    [
        ({"quantity": D(0)}, "quantity"),
        ({"limit_price": D("NaN")}, "limit_price"),
        ({"quantity": 5}, "quantity"),
        ({"order_type": OrderType.STOP_LIMIT}, "stop price"),
        ({"side": Side.SELL}, "entries are buys"),
        ({"reservation_id": None}, "reservation"),
        ({"role": OrderRole.EXIT}, "exits and stops are sells"),
    ],
)
def test_request_validation(kw: dict[str, object], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        req(**kw)


def test_fill_validation() -> None:
    with pytest.raises(ValueError, match="fill quantity"):
        Fill("f", "c", D(0), D(1), D(0), T0)


def test_order_views() -> None:
    o = order()
    assert o.remaining == D(10)
    assert o.average_price is None
    assert o.is_open
    assert not order(OrderStatus.FILLED).is_open


def test_transitions_move_forward_only() -> None:
    o = order(OrderStatus.SUBMITTED)
    assert transition(o, OrderStatus.SUBMITTED, T0) is o
    assert transition(o, OrderStatus.ACCEPTED, T0, "ok").detail == "ok"
    with pytest.raises(IllegalTransitionError):
        transition(order(OrderStatus.PARTIALLY_FILLED), OrderStatus.ACCEPTED, T0)
    with pytest.raises(IllegalTransitionError):
        transition(order(OrderStatus.FILLED), OrderStatus.CANCELED, T0)
    assert is_stale(order(OrderStatus.PARTIALLY_FILLED), OrderStatus.SUBMITTED)
    assert not is_stale(order(OrderStatus.FILLED), OrderStatus.SUBMITTED)
    assert not is_stale(order(), OrderStatus.CANCELED)


def test_filled_status_waits_for_the_fills() -> None:
    o = order()
    held = transition(o, OrderStatus.FILLED, T0 + timedelta(seconds=5))
    assert held.status is OrderStatus.ACCEPTED
    assert held.updated_at == T0 + timedelta(seconds=5)
    part = apply_fill(o, fill())
    assert transition(part, OrderStatus.FILLED, T0).status is OrderStatus.PARTIALLY_FILLED
    sub = replace(o, status=OrderStatus.SUBMITTED)
    assert transition(sub, OrderStatus.FILLED, T0).status is OrderStatus.SUBMITTED


def test_fills_accumulate_ignore_duplicates_and_refuse_overfills() -> None:
    o = apply_fill(order(), fill())
    assert o.status is OrderStatus.PARTIALLY_FILLED
    assert apply_fill(o, fill()) is o
    o = apply_fill(o, fill("f2", "6", "110"))
    assert o.status is OrderStatus.FILLED
    assert o.average_price == D(106)
    assert o.fees == D("0.2")
    with pytest.raises(OverfillError):
        apply_fill(o, fill("f3", "1"))
    with pytest.raises(ValueError, match="belongs to"):
        apply_fill(o, fill("f4", cid="other"))


def test_late_fill_after_cancel_counts_but_keeps_the_status() -> None:
    cancelled = order(OrderStatus.CANCELED)
    late = apply_fill(cancelled, fill())
    assert late.status is OrderStatus.CANCELED
    assert late.filled_quantity == D(4)
    assert apply_fill(late, fill("f2", "6")).status is OrderStatus.FILLED


def test_filled_report_with_some_fills_but_a_lagging_status_becomes_partial() -> None:
    o = order(OrderStatus.ACCEPTED, filled_quantity=D(4))
    assert transition(o, OrderStatus.FILLED, T0).status is OrderStatus.PARTIALLY_FILLED


@pytest.mark.parametrize("fee", ["-0.000000001", "1", "1.1"])
def test_a_coin_fee_must_be_less_than_its_fill(fee: str) -> None:
    with pytest.raises(ValueError, match="fee in the coin"):
        Fill("f", "o", Decimal(1), Decimal(1), Decimal(0), T0, Decimal(fee))
    assert Fill("f", "o", Decimal(1), Decimal(1), Decimal(0), T0, Decimal("0.999")).fee_quantity
