"""The broker interface every venue adapter implements, its errors, and the key check."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Protocol

from tradex_core.market import AssetClass
from tradex_execution.fees import CoinFees
from tradex_execution.model import BrokerAccount, BrokerOrder, Fill, KeyPermissions, OrderRequest


class BrokerError(RuntimeError):
    """Base class for broker failures."""


class BrokerUnavailableError(BrokerError):
    """Timeout, 5xx, connection error or 429: the outcome of the request is unknown."""


class OrderRejectedError(BrokerError):
    """The broker definitely refused the order (4xx with a reason). Nothing was placed."""


class Broker(Protocol):
    venue: str

    def supports_brackets(self, asset_class: AssetClass) -> bool: ...

    def coin_fees(self, asset_class: AssetClass) -> CoinFees | None:
        """The fees taken from the coins you buy; None if this venue takes them in cash."""
        ...

    def submit(self, request: OrderRequest) -> BrokerOrder: ...

    def cancel(self, client_order_id: str) -> None: ...

    def get_order(self, client_order_id: str) -> BrokerOrder | None: ...

    def open_orders(self) -> Sequence[BrokerOrder]: ...

    def positions(self) -> dict[str, Decimal]: ...  # symbol -> quantity

    def account(self) -> BrokerAccount: ...

    def fills(self, since: datetime) -> Sequence[Fill]: ...

    def key_permissions(self) -> KeyPermissions: ...


class UnsafeKeyError(RuntimeError):
    """The key can withdraw (or we can't tell, for a live key): refuse to run (doc 08)."""


def check_key_permissions(perms: KeyPermissions, *, live: bool) -> None:
    """Startup check: trading keys must never be able to move money out."""
    if perms.can_withdraw is True:
        raise UnsafeKeyError(f"key can withdraw funds: {perms.detail}")
    if perms.can_withdraw is None and live:
        raise UnsafeKeyError(f"can't confirm the live key has no withdrawal rights: {perms.detail}")
    if not perms.can_trade:
        raise UnsafeKeyError(f"key can't trade: {perms.detail}")
