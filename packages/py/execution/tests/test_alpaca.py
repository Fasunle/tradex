"""AlpacaBroker against a fake Alpaca (httpx.MockTransport): no network, recorded-style JSON."""

import json
from datetime import timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest

from tradex_core.market import AssetClass
from tradex_execution.alpaca import PAPER_URL, AlpacaBroker, LiveEndpointRefusedError
from tradex_execution.broker import BrokerError, BrokerUnavailableError, OrderRejectedError
from tradex_execution.model import OrderStatus
from tradex_execution.orders import build_protective_stop
from tradex_execution.testing import COIN, SPECS, T0, Rig, make_rig

D = Decimal
ENTRY = "tx-entry"


def row(cid: str = ENTRY, status: str = "new", **kw: Any) -> dict[str, Any]:
    return {"id": f"oid-{cid}", "client_order_id": cid, "status": status, "filled_qty": "0", **kw}


LEG = {"id": "oid-leg", "client_order_id": "alpaca-made-up", "status": "held", "type": "stop"}


class FakeAlpaca:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.routes: dict[tuple[str, str], Any] = {}

    def on(self, method: str, path: str, *responses: Any) -> None:
        self.routes[(method, path)] = list(responses)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        queue = self.routes.get((request.method, request.url.path))
        if not queue:
            return httpx.Response(404, json={"message": "not found"})
        nxt = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(nxt, Exception):
            raise nxt
        if isinstance(nxt, httpx.Response):
            return nxt
        return httpx.Response(200, json=nxt)

    def body(self, i: int = -1) -> dict[str, Any]:
        return dict(json.loads(self.requests[i].content))


@pytest.fixture
def fake() -> FakeAlpaca:
    return FakeAlpaca()


@pytest.fixture
def broker(fake: FakeAlpaca) -> AlpacaBroker:
    return AlpacaBroker("key", "secret", symbols=["BTC/USD"], transport=httpx.MockTransport(fake))


def test_refuses_a_live_url_without_the_live_switch() -> None:
    with pytest.raises(LiveEndpointRefusedError):
        AlpacaBroker("k", "s", symbols=[], base_url="https://api.alpaca.markets")
    AlpacaBroker("k", "s", symbols=[], base_url="https://api.alpaca.markets", live=True)
    assert PAPER_URL.startswith("https://paper-api")


def test_stock_entry_is_an_oto_order_with_a_stop_loss(
    fake: FakeAlpaca, broker: AlpacaBroker, rig: Rig
) -> None:
    fake.on("POST", "/v2/orders", row(rig.entry().client_order_id, "accepted", legs=[LEG]))
    ack = broker.submit(rig.entry())
    body = fake.body()
    assert body["order_class"] == "oto"
    assert body["stop_loss"] == {"stop_price": "95"}
    assert body["time_in_force"] == "day"
    assert body["client_order_id"] == rig.entry().client_order_id
    assert ack.status is OrderStatus.ACCEPTED
    assert ack.legs == (rig.entry().client_order_id + "-sl",)
    assert fake.requests[0].headers["APCA-API-KEY-ID"] == "key"


def test_crypto_has_no_bracket_and_stop_limits_send_the_stop(
    fake: FakeAlpaca, broker: AlpacaBroker, rig: Rig
) -> None:
    fake.on("POST", "/v2/orders", row("c"))
    broker.submit(rig.entry("1", "50000", ref=COIN, stop="48000"))
    body = fake.body()
    assert "order_class" not in body
    assert body["time_in_force"] == "gtc"
    assert body["symbol"] == "BTC/USD"
    stop = build_protective_stop(
        rig.entry("1", "50000", ref=COIN, stop="48000", key="r2"), filled=D(1), spec=SPECS[COIN]
    )
    broker.submit(stop)
    assert fake.body()["stop_price"] == "48000"
    assert fake.body()["type"] == "stop_limit"


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (httpx.Response(422, json={"message": "insufficient qty"}), OrderRejectedError),
        (httpx.Response(429), BrokerUnavailableError),
        (httpx.Response(503), BrokerUnavailableError),
        (httpx.ConnectTimeout("slow"), BrokerUnavailableError),
    ],
)
def test_submit_errors(
    fake: FakeAlpaca, broker: AlpacaBroker, rig: Rig, response: Any, error: type[Exception]
) -> None:
    fake.on("POST", "/v2/orders", response)
    with pytest.raises(error):
        broker.submit(rig.entry())


def test_get_order_by_client_id_and_its_stop_leg_alias(
    fake: FakeAlpaca, broker: AlpacaBroker
) -> None:
    lookup = "/v2/orders:by_client_order_id"
    fake.on("GET", lookup, row(status="filled", filled_qty="10", legs=[LEG]))
    order = broker.get_order(ENTRY)
    assert order is not None
    assert order.status is OrderStatus.FILLED
    assert order.filled_quantity == D(10)
    assert fake.requests[-1].url.params["nested"] == "true"
    leg = broker.get_order(ENTRY + "-sl")
    assert leg is not None
    assert leg.client_order_id == ENTRY + "-sl"
    assert leg.status is OrderStatus.ACCEPTED
    assert leg.legs == ()
    fake.on("GET", lookup, row())  # no legs
    assert broker.get_order(ENTRY + "-sl") is None
    fake.on("GET", lookup, httpx.Response(404))
    assert broker.get_order(ENTRY) is None
    assert broker.get_order(ENTRY + "-sl") is None


def test_unknown_status_and_http_errors_are_broker_errors(
    fake: FakeAlpaca, broker: AlpacaBroker
) -> None:
    fake.on("GET", "/v2/orders:by_client_order_id", row(status="weird"))
    with pytest.raises(BrokerError, match="unknown Alpaca order status"):
        broker.get_order(ENTRY)
    fake.on("GET", "/v2/positions", httpx.Response(403, text="forbidden"))
    with pytest.raises(BrokerError, match="403"):
        broker.positions()


def test_cancel(fake: FakeAlpaca, broker: AlpacaBroker) -> None:
    fake.on("GET", "/v2/orders:by_client_order_id", row())
    fake.on("DELETE", "/v2/orders/oid-tx-entry", httpx.Response(204))
    broker.cancel(ENTRY)
    assert fake.requests[-1].method == "DELETE"
    fake.on("DELETE", "/v2/orders/oid-tx-entry", httpx.Response(422))  # already filled
    broker.cancel(ENTRY)
    fake.on("DELETE", "/v2/orders/oid-tx-entry", httpx.Response(403))
    with pytest.raises(BrokerError):
        broker.cancel(ENTRY)
    fake.on("GET", "/v2/orders:by_client_order_id", httpx.Response(404))
    n = len(fake.requests)
    broker.cancel(ENTRY)
    assert len(fake.requests) == n + 1  # lookup only


def test_open_orders_positions_and_account(fake: FakeAlpaca, broker: AlpacaBroker) -> None:
    fake.on("GET", "/v2/orders", [row(), row("b", "partially_filled", filled_qty="2")])
    assert [o.status for o in broker.open_orders()] == [
        OrderStatus.ACCEPTED,
        OrderStatus.PARTIALLY_FILLED,
    ]
    fake.on(
        "GET", "/v2/positions", [{"symbol": "BTCUSD", "qty": "0.5"}, {"symbol": "AAPL", "qty": "3"}]
    )
    assert broker.positions() == {"BTC/USD": D("0.5"), "AAPL": D(3)}
    fake.on("GET", "/v2/account", {"cash": "1000.50", "equity": "1500", "status": "ACTIVE"})
    acct = broker.account()
    assert (acct.cash, acct.equity, acct.currency) == (D("1000.50"), D(1500), "USD")


def test_key_permissions(fake: FakeAlpaca, broker: AlpacaBroker) -> None:
    fake.on("GET", "/v2/account", {"cash": "1", "equity": "1", "status": "ACTIVE"})
    perms = broker.key_permissions()
    assert perms.can_trade
    assert perms.can_withdraw is False
    fake.on("GET", "/v2/account", {"status": "ACTIVE", "trading_blocked": True})
    assert not broker.key_permissions().can_trade


def _activity(i: int, order_id: str) -> dict[str, Any]:
    at = (T0 + timedelta(seconds=i)).isoformat()
    return {
        "id": f"act-{i}",
        "order_id": order_id,
        "qty": "1",
        "price": "100.5",
        "transaction_time": at,
    }


def test_fills_page_through_activities_and_map_to_client_ids(
    fake: FakeAlpaca, broker: AlpacaBroker
) -> None:
    fake.on("GET", "/v2/orders:by_client_order_id", row(legs=[LEG]))
    broker.get_order(ENTRY)  # registers the entry and its leg
    first_page = [_activity(i, "oid-tx-entry") for i in range(100)]
    second_page = [_activity(100, "oid-leg"), _activity(101, "oid-other"), _activity(102, "gone")]
    fake.on("GET", "/v2/account/activities/FILL", first_page, second_page)
    fake.on("GET", "/v2/orders/oid-other", row("someone-else-cid"))
    fills = broker.fills(T0)
    assert len(fills) == 102
    assert fills[0].client_order_id == ENTRY
    assert fills[0].price == D("100.5")
    assert fills[100].client_order_id == ENTRY + "-sl"
    assert fills[101].client_order_id == "someone-else-cid"
    page_req = [r for r in fake.requests if r.url.path.endswith("FILL")]
    assert page_req[1].url.params["page_token"] == "act-99"
    assert page_req[0].url.params["after"] == T0.isoformat()


def test_cancel_a_bracket_stop_leg_by_its_alias(fake: FakeAlpaca, broker: AlpacaBroker) -> None:
    """Regression: the ``-sl`` alias isn't an Alpaca client id, so the by-client-id lookup
    404'd and the stop leg was never cancelled (flatten needs it gone before it can sell)."""
    fake.on("GET", "/v2/orders:by_client_order_id", row(status="filled", legs=[LEG]))
    fake.on("DELETE", "/v2/orders/oid-leg", httpx.Response(204))
    broker.cancel(ENTRY + "-sl")
    assert fake.requests[-1].method == "DELETE"
    assert fake.requests[-1].url.path == "/v2/orders/oid-leg"
    assert fake.requests[-2].url.params["client_order_id"] == ENTRY  # looked up the parent
    fake.on("GET", "/v2/orders:by_client_order_id", row(status="filled"))  # no leg any more
    n = len(fake.requests)
    broker.cancel(ENTRY + "-sl")
    assert len(fake.requests) == n + 1  # lookup only


def test_only_crypto_pays_its_fee_in_the_coin(broker: AlpacaBroker) -> None:
    fees = broker.coin_fees(AssetClass.CRYPTO)
    assert fees is not None
    assert (fees.taker, fees.maker, fees.step) == (D("0.0025"), D("0.0015"), D("0.000000001"))
    assert broker.coin_fees(AssetClass.EQUITY) is None


def test_a_reply_that_isnt_json_counts_as_no_reply(broker: AlpacaBroker, fake: FakeAlpaca) -> None:
    """It used to end the whole sync, so no stop was placed; an order's outcome was lost."""
    page = httpx.Response(200, text="<html>maintenance</html>")
    fake.on("GET", "/v2/positions", page)
    fake.on("POST", "/v2/orders", page)
    with pytest.raises(BrokerUnavailableError, match="/v2/positions: the reply isn't JSON"):
        broker.positions()
    with pytest.raises(BrokerUnavailableError, match="/v2/orders: the reply isn't JSON"):
        broker.submit(make_rig().entry(ref=COIN))
