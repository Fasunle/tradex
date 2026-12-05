from decimal import Decimal

import pytest

from tradex_execution.model import OrderRole, OrderType
from tradex_execution.orders import (
    MAX_ID_LEN,
    OrderBuildError,
    band,
    build_entry,
    build_exit,
    build_protective_stop,
    client_order_id,
    protective_stop_id,
)
from tradex_execution.testing import COIN, SPECS, STOCK
from tradex_risk.model import CheckResult, Decision

D = Decimal


def decision(qty: str = "10.7", stop: str | None = "95.004", *, ok: bool = True) -> Decision:
    return Decision(
        ok,
        D(qty),
        D(stop) if stop else None,
        (CheckResult("x", ok, ""),),
        reservation_id="r1" if ok else None,
    )


def test_client_ids_are_deterministic_and_short() -> None:
    a = client_order_id("b1", "AAPL", "entry", "r1")
    assert a == client_order_id("b1", "AAPL", "entry", "r1")
    assert a != client_order_id("b1", "AAPL", "entry", "r2")
    assert len(a) == MAX_ID_LEN
    assert a.startswith("tx-")
    assert protective_stop_id(a, D(1)) != protective_stop_id(a, D(2))


def test_entry_is_banded_rounded_and_carries_the_stop() -> None:
    r = build_entry(decision(), bot_id="b1", spec=SPECS[STOCK], last_price=D("100.009"))
    assert r.quantity == D(10)  # lot 1, rounded down
    assert r.limit_price == D("100.50")  # 100.009 * 1.005 = 100.509 -> down to the tick
    assert r.attach_stop == D("95.01")  # long stop rounds up (toward entry, less risk)
    assert r.reservation_id == "r1"
    assert r.role is OrderRole.ENTRY
    no_stop = build_entry(decision(stop=None), bot_id="b1", spec=SPECS[STOCK], last_price=D(100))
    assert no_stop.attach_stop is None
    custom = build_entry(
        decision(), bot_id="b1", spec=SPECS[STOCK], last_price=D(100), price_band=D(0)
    )
    assert custom.limit_price == D(100)


@pytest.mark.parametrize(
    ("dec", "match"),
    [
        (decision(ok=False), "approved"),
        (decision("0.5"), "zero"),
        (decision(stop="101"), "not below"),
    ],
)
def test_entry_refusals(dec: Decision, match: str) -> None:
    with pytest.raises(OrderBuildError, match=match):
        build_entry(dec, bot_id="b1", spec=SPECS[STOCK], last_price=D(100))


def test_exit_never_sells_more_than_held() -> None:
    r = build_exit(
        bot_id="b1",
        spec=SPECS[COIN],
        quantity=D(5),
        held=D("0.12345"),
        last_price=D(50000),
        key="k",
    )
    assert r.quantity == D("0.1234")
    assert r.limit_price == D("49500.00")
    with pytest.raises(OrderBuildError, match="nothing"):
        build_exit(
            bot_id="b1", spec=SPECS[COIN], quantity=D(1), held=D(0), last_price=D(1), key="k"
        )


def test_protective_stop() -> None:
    entry = build_entry(decision("1", "48000"), bot_id="b1", spec=SPECS[COIN], last_price=D(50000))
    stop = build_protective_stop(entry, filled=D("0.5"), spec=SPECS[COIN])
    assert stop.order_type is OrderType.STOP_LIMIT
    assert stop.stop_price == D(48000)
    assert stop.limit_price == D("47520.00")
    assert stop.quantity == D("0.5")
    bare = build_entry(decision("1", None), bot_id="b1", spec=SPECS[COIN], last_price=D(50000))
    with pytest.raises(OrderBuildError, match="no stop"):
        build_protective_stop(bare, filled=D(1), spec=SPECS[COIN])
    assert band(COIN) == D("0.01")
