from decimal import Decimal
from typing import Any

import pytest

from tradex_core.market import InstrumentSpec
from tradex_execution.model import OrderRole, OrderType
from tradex_execution.orders import (
    MAX_ID_LEN,
    OrderBuildError,
    band,
    build_entry,
    build_exit,
    build_protective_stop,
    build_replacement_stop,
    client_order_id,
    protective_stop_id,
    tradable,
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


def test_replacement_stop_keeps_the_level_and_its_id_is_repeatable() -> None:
    def build(qty: str = "0.5", stop: str = "99.001", key: str = "k", bot: str = "b1") -> Any:
        return build_replacement_stop(
            bot_id=bot, spec=SPECS[COIN], quantity=Decimal(qty), stop=Decimal(stop), key=key
        )

    order = build()
    assert order.stop_price == Decimal("99.01")  # up to the tick, never down
    assert order.limit_price == Decimal("98.01")  # 1% band below, rounded down
    assert order.quantity == Decimal("0.5")
    assert order.client_order_id == build().client_order_id
    assert len({build(key=k, bot=b).client_order_id for k in "kl" for b in ("b1", "b2")}) == 4
    with pytest.raises(OrderBuildError, match=r"^nothing to protect$"):
        build(qty="0.00001")


def test_a_remainder_counts_only_if_the_venue_would_trade_it() -> None:
    spec = InstrumentSpec(COIN, "USD", D("0.01"), D("0.0001"), None, D("0.002"))
    assert tradable(D("0.002"), COIN, {COIN: spec})
    assert not tradable(D("0.0019999"), COIN, {COIN: spec})
    assert tradable(D("0.0000000001"), COIN, {})  # rules unknown: never forgotten
    assert not tradable(D(0), COIN, {})
