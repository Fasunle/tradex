"""Building the execution side from settings (spec 008).

- ``build_broker``: Alpaca **paper** unless all three live switches are on
  (``TRADEX_TRADING_MODE=live`` + ``TRADEX_LIVE_TRADING_CONFIRMED=true`` +
  ``TRADEX_EXECUTION_LIVE_ENABLED=true``). Switching any of them on needs the user's approval.
- ``broker_check``: the start-up check. Refuses keys that can withdraw (or, for live, keys whose
  permissions can't be confirmed) and reads the account once.
- ``TransferRecorder``: an event sink that also writes detected deposits/withdrawals to the DB.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol

import httpx

from tradex_core.settings import Settings
from tradex_data.config import DataSettings
from tradex_execution.alpaca import PAPER_URL, AlpacaBroker
from tradex_execution.broker import Broker, BrokerError, UnsafeKeyError, check_key_permissions
from tradex_execution.oms import EventSink


class ExecutionConfigError(RuntimeError):
    """Execution can't start with these settings (missing keys, live not fully enabled)."""


def live_execution_allowed(settings: Settings) -> bool:
    # Settings already refuses live without the confirmation, so is_live implies confirmed.
    return settings.is_live and settings.live_trading_confirmed and settings.execution_live_enabled


def build_broker(
    settings: Settings,
    data: DataSettings,
    *,
    symbols: Iterable[str],
    transport: httpx.BaseTransport | None = None,
) -> Broker:
    if settings.is_live and not live_execution_allowed(settings):
        raise ExecutionConfigError(
            "live mode needs TRADEX_EXECUTION_LIVE_ENABLED=true as well (ask before enabling)"
        )
    if data.alpaca_api_key_id is None or data.alpaca_api_secret_key is None:
        raise ExecutionConfigError(
            "set TRADEX_ALPACA_API_KEY_ID and TRADEX_ALPACA_API_SECRET_KEY (paper keys)"
        )
    live = live_execution_allowed(settings)
    url = data.alpaca_trading_url if live else PAPER_URL
    return AlpacaBroker(
        data.alpaca_api_key_id.get_secret_value(),
        data.alpaca_api_secret_key.get_secret_value(),
        symbols=symbols,
        base_url=url,
        live=live,
        transport=transport,
    )


@dataclass(frozen=True, slots=True)
class BrokerCheck:
    ok: bool
    venue: str
    live: bool
    detail: str
    cash: Decimal | None = None
    equity: Decimal | None = None


def broker_check(broker: Broker, *, live: bool) -> BrokerCheck:
    try:
        perms = broker.key_permissions()
        check_key_permissions(perms, live=live)
        account = broker.account()
    except UnsafeKeyError as exc:
        return BrokerCheck(False, broker.venue, live, f"refused: {exc}")
    except BrokerError as exc:
        return BrokerCheck(False, broker.venue, live, f"broker unreachable: {exc}")
    return BrokerCheck(True, broker.venue, live, perms.detail, account.cash, account.equity)


def format_check(check: BrokerCheck) -> str:
    mode = "LIVE" if check.live else "paper"
    lines = [f"broker {check.venue} ({mode}): {'OK' if check.ok else 'FAILED'}", check.detail]
    if check.cash is not None:
        lines.append(f"cash {check.cash}  equity {check.equity}")
    return "\n".join(lines) + "\n"


class TransferLog(Protocol):
    def record(
        self, venue: str, amount: Decimal, currency: str, at: datetime, note: str
    ) -> None: ...


@dataclass
class TransferRecorder:
    """Passes every event on and stores ``external_transfer`` events."""

    inner: EventSink
    log: TransferLog
    venue: str
    currency: str
    clock: Callable[[], datetime]

    def emit(self, kind: str, payload: Mapping[str, Any]) -> None:
        if kind == "external_transfer":
            amount = Decimal(str(payload["amount"]))
            signed = amount if payload["kind"] == "deposit" else -amount
            self.log.record(self.venue, signed, self.currency, self.clock(), "reconciliation")
        self.inner.emit(kind, payload)
