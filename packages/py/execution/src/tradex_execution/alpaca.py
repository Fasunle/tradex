"""``AlpacaBroker``: Alpaca Trading API v2 (paper by default). https://docs.alpaca.markets/

- Orders carry our ``client_order_id``; Alpaca refuses a second order with the same id.
- Stocks: limit entry with an attached stop-loss (``order_class=oto``). Alpaca names the stop leg
  itself, so the adapter reports it under our alias (``<entry id>-sl``) and maps its fills back.
- Crypto: no brackets on Alpaca, so the OMS places the protective stop-limit after the fill.
- Crypto buys pay their fee in the coin, which the fills don't show: see ``fees`` (spec 020).
- Fills come from account activities (``FILL``), resolved to client ids by order lookups.
- Errors: timeouts, 429 and 5xx -> ``BrokerUnavailableError`` (outcome unknown); 4xx on submit
  -> ``OrderRejectedError``; 404 on a lookup -> ``None``.
- Keys come from the environment (``SecretStr``) and are never logged.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any

import httpx

from tradex_core.market import AssetClass
from tradex_execution.broker import BrokerError, BrokerUnavailableError, OrderRejectedError
from tradex_execution.fees import ALPACA_CRYPTO_FEES, CoinFees
from tradex_execution.model import (
    BrokerAccount,
    BrokerOrder,
    Fill,
    KeyPermissions,
    OrderRequest,
    OrderStatus,
    OrderType,
)
from tradex_execution.orders import BRACKET_SUFFIX

PAPER_URL = "https://paper-api.alpaca.markets"
_PAGE = 100
# 404: already gone; 422: already filled or cancelled. Either way nothing is left to cancel.
_CANCEL_OK = {
    httpx.codes.OK,
    httpx.codes.NO_CONTENT,
    httpx.codes.NOT_FOUND,
    httpx.codes.UNPROCESSABLE_ENTITY,
}
_STATUS = {
    "pending_new": OrderStatus.SUBMITTED,
    "new": OrderStatus.ACCEPTED,
    "accepted": OrderStatus.ACCEPTED,
    "accepted_for_bidding": OrderStatus.ACCEPTED,
    "held": OrderStatus.ACCEPTED,  # bracket legs wait for the entry
    "calculated": OrderStatus.ACCEPTED,
    "stopped": OrderStatus.ACCEPTED,
    "suspended": OrderStatus.ACCEPTED,
    "pending_cancel": OrderStatus.ACCEPTED,
    "pending_replace": OrderStatus.ACCEPTED,
    "done_for_day": OrderStatus.ACCEPTED,
    "partially_filled": OrderStatus.PARTIALLY_FILLED,
    "filled": OrderStatus.FILLED,
    "canceled": OrderStatus.CANCELED,
    "replaced": OrderStatus.CANCELED,
    "expired": OrderStatus.EXPIRED,
    "rejected": OrderStatus.REJECTED,
}


class LiveEndpointRefusedError(RuntimeError):
    """A non-paper URL without the explicit live switch (spec 008: live needs your approval)."""


def _dec(value: Any) -> Decimal:
    return Decimal(str(value))


class AlpacaBroker:
    venue = "alpaca"

    def __init__(
        self,
        key_id: str,
        secret: str,
        *,
        symbols: Iterable[str],
        base_url: str = PAPER_URL,
        live: bool = False,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 10.0,
    ) -> None:
        if "paper-api" not in base_url and not live:
            raise LiveEndpointRefusedError(f"{base_url} is not the paper endpoint")
        self._http = httpx.Client(
            base_url=base_url,
            headers={"APCA-API-KEY-ID": key_id, "APCA-API-SECRET-KEY": secret},
            transport=transport,
            timeout=timeout,
        )
        # Positions come back as "BTCUSD"; orders use "BTC/USD". Required: without the list no
        # coin is ever recognised.
        self._symbols = {s.replace("/", ""): s for s in symbols}
        self._aliases: dict[str, str] = {}  # broker order id -> our client id (incl. legs)

    # ------------------------------------------------------------------ HTTP

    def _call(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = self._http.request(method, path, **kwargs)
        except httpx.HTTPError as exc:  # timeouts, connection errors
            raise BrokerUnavailableError(f"{method} {path}: {type(exc).__name__}") from exc
        code = response.status_code
        if code == httpx.codes.TOO_MANY_REQUESTS or code >= httpx.codes.INTERNAL_SERVER_ERROR:
            raise BrokerUnavailableError(f"{method} {path}: HTTP {response.status_code}")
        return response

    @staticmethod
    def _json(response: httpx.Response) -> Any:
        if response.is_error:
            raise BrokerError(f"HTTP {response.status_code}: {response.text[:200]}")
        return AlpacaBroker._body(response)

    @staticmethod
    def _body(response: httpx.Response) -> Any:
        try:
            return response.json()
        except ValueError as exc:  # an answer we can't read is no answer
            path = response.request.url.path
            raise BrokerUnavailableError(f"{path}: the reply isn't JSON") from exc

    # ------------------------------------------------------------------ Broker

    def supports_brackets(self, asset_class: AssetClass) -> bool:
        return asset_class is AssetClass.EQUITY

    def coin_fees(self, asset_class: AssetClass) -> CoinFees | None:
        return ALPACA_CRYPTO_FEES if asset_class is AssetClass.CRYPTO else None

    def submit(self, request: OrderRequest) -> BrokerOrder:
        # Stops we place ourselves stay until cancelled; a day stop would lapse at the close.
        lasting = (
            request.ref.asset_class is AssetClass.CRYPTO
            or request.order_type is OrderType.STOP_LIMIT
        )
        body: dict[str, Any] = {
            "symbol": request.ref.symbol,
            "qty": str(request.quantity),
            "side": request.side.value,
            "type": request.order_type.value,
            "time_in_force": "gtc" if lasting else "day",
            "limit_price": str(request.limit_price),
            "client_order_id": request.client_order_id,
        }
        if request.order_type is OrderType.STOP_LIMIT:
            body["stop_price"] = str(request.stop_price)
        if request.attach_stop is not None and self.supports_brackets(request.ref.asset_class):
            body["order_class"] = "oto"
            body["stop_loss"] = {"stop_price": str(request.attach_stop)}
        response = self._call("POST", "/v2/orders", json=body)
        if response.is_error:
            raise OrderRejectedError(f"HTTP {response.status_code}: {response.text[:200]}")
        return self._view(self._body(response))

    def cancel(self, client_order_id: str) -> None:
        if client_order_id.endswith(BRACKET_SUFFIX):  # our alias: cancel the parent's stop leg
            parent = self._raw_order(client_order_id.removesuffix(BRACKET_SUFFIX))
            found = self._stop_leg(parent) if parent is not None else None
        else:
            found = self._raw_order(client_order_id)
        if found is None:
            return
        response = self._call("DELETE", f"/v2/orders/{found['id']}")
        if response.status_code not in _CANCEL_OK:
            self._json(response)

    def get_order(self, client_order_id: str) -> BrokerOrder | None:
        if client_order_id.endswith(BRACKET_SUFFIX):  # our alias for a stop leg
            parent = self._raw_order(client_order_id.removesuffix(BRACKET_SUFFIX))
            leg = self._stop_leg(parent) if parent is not None else None
            return None if leg is None else self._view(leg, alias=client_order_id)
        found = self._raw_order(client_order_id)
        return None if found is None else self._view(found)

    def open_orders(self) -> Sequence[BrokerOrder]:
        rows = self._json(self._call("GET", "/v2/orders", params={"status": "open"}))
        return [self._view(r) for r in rows]

    def positions(self) -> dict[str, Decimal]:
        rows = self._json(self._call("GET", "/v2/positions"))
        return {self._symbols.get(r["symbol"], r["symbol"]): _dec(r["qty"]) for r in rows}

    def account(self) -> BrokerAccount:
        row = self._json(self._call("GET", "/v2/account"))
        return BrokerAccount(_dec(row["cash"]), _dec(row["equity"]), row.get("currency", "USD"))

    def fills(self, since: datetime) -> Sequence[Fill]:
        out: list[Fill] = []
        params: dict[str, Any] = {
            "after": since.isoformat(),
            "direction": "asc",
            "page_size": _PAGE,
        }
        while True:
            rows = self._json(self._call("GET", "/v2/account/activities/FILL", params=params))
            for row in rows:
                cid = self._client_id(row["order_id"])
                if cid is None:
                    continue
                out.append(
                    Fill(
                        row["id"],
                        cid,
                        _dec(row["qty"]),
                        _dec(row["price"]),
                        Decimal(0),  # stocks: no commission; crypto buys: ``coin_fees``
                        datetime.fromisoformat(row["transaction_time"]),
                    )
                )
            if len(rows) < _PAGE:
                return out
            params = {**params, "page_token": rows[-1]["id"]}

    def key_permissions(self) -> KeyPermissions:
        row = self._json(self._call("GET", "/v2/account"))
        can_trade = row.get("status") == "ACTIVE" and not row.get("trading_blocked", False)
        return KeyPermissions(
            can_trade=can_trade,
            can_withdraw=False,
            detail="Alpaca Trading API keys have no transfer or withdrawal endpoints",
        )

    # ------------------------------------------------------------------ helpers

    def _raw_order(self, client_order_id: str) -> dict[str, Any] | None:
        response = self._call(
            "GET",
            "/v2/orders:by_client_order_id",
            params={"client_order_id": client_order_id, "nested": "true"},
        )
        if response.status_code == httpx.codes.NOT_FOUND:
            return None
        row: dict[str, Any] = self._json(response)
        self._aliases[row["id"]] = row["client_order_id"]
        leg = self._stop_leg(row)
        if leg is not None:
            self._aliases[leg["id"]] = row["client_order_id"] + BRACKET_SUFFIX
        return row

    @staticmethod
    def _stop_leg(parent: dict[str, Any]) -> dict[str, Any] | None:
        for leg in parent.get("legs") or ():
            if leg.get("type") in {"stop", "stop_limit"}:
                return dict(leg)
        return None

    def _client_id(self, broker_order_id: str) -> str | None:
        if broker_order_id in self._aliases:
            return self._aliases[broker_order_id]
        response = self._call("GET", f"/v2/orders/{broker_order_id}")
        if response.status_code == httpx.codes.NOT_FOUND:
            return None
        row = self._json(response)
        cid = str(row["client_order_id"])
        self._aliases[broker_order_id] = cid
        return cid

    def _view(self, row: dict[str, Any], *, alias: str | None = None) -> BrokerOrder:
        status = _STATUS.get(row["status"])
        if status is None:
            raise BrokerError(f"unknown Alpaca order status {row['status']!r}")
        cid = alias or row["client_order_id"]
        legs: tuple[str, ...] = ()
        if alias is None and self._stop_leg(row) is not None:
            legs = (cid + BRACKET_SUFFIX,)
        return BrokerOrder(cid, row["id"], status, _dec(row.get("filled_qty") or 0), legs=legs)
