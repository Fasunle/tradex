import io
from decimal import Decimal

import httpx
import pytest
from pydantic import SecretStr

from tradex_core.settings import Settings, TradingMode
from tradex_data.config import DataSettings
from tradex_engine.cli import main
from tradex_engine.execution_wiring import (
    ExecutionConfigError,
    TransferRecorder,
    broker_check,
    build_broker,
    format_check,
    live_execution_allowed,
)
from tradex_execution.alpaca import PAPER_URL, AlpacaBroker
from tradex_execution.broker import BrokerUnavailableError
from tradex_execution.model import KeyPermissions
from tradex_execution.simulated import SimulatedBroker
from tradex_execution.testing import T0, RecordingEvents

D = Decimal
KEYS = DataSettings(
    alpaca_api_key_id=SecretStr("kid"),
    alpaca_api_secret_key=SecretStr("secret"),
    alpaca_trading_url="https://api.alpaca.markets",
)


def live(flag: bool) -> Settings:
    return Settings(
        trading_mode=TradingMode.LIVE, live_trading_confirmed=True, execution_live_enabled=flag
    )


def test_paper_is_the_default_and_ignores_a_live_url() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, json={"cash": "1", "equity": "1", "status": "ACTIVE"})

    broker = build_broker(Settings(), KEYS, symbols=[], transport=httpx.MockTransport(handler))
    assert isinstance(broker, AlpacaBroker)
    broker.account()
    assert seen[0].startswith(PAPER_URL)
    assert not live_execution_allowed(Settings())


def test_live_needs_all_three_switches() -> None:
    with pytest.raises(ExecutionConfigError, match="EXECUTION_LIVE_ENABLED"):
        build_broker(live(False), KEYS, symbols=[])
    assert live_execution_allowed(live(True))
    assert isinstance(build_broker(live(True), KEYS, symbols=[]), AlpacaBroker)


def test_missing_keys() -> None:
    with pytest.raises(ExecutionConfigError, match="ALPACA_API_KEY_ID"):
        build_broker(
            Settings(), DataSettings(alpaca_api_key_id=None, alpaca_api_secret_key=None), symbols=[]
        )


def test_empty_key_lines_count_as_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    # Regression: `.env.example` ships `TRADEX_ALPACA_API_KEY_ID=`; an empty value used to become
    # SecretStr(""), skip this check and reach Alpaca as a confusing "HTTP 401: unauthorized".
    monkeypatch.setenv("TRADEX_ALPACA_API_KEY_ID", "")
    monkeypatch.setenv("TRADEX_ALPACA_API_SECRET_KEY", "")
    with pytest.raises(ExecutionConfigError, match="ALPACA_API_KEY_ID"):
        build_broker(Settings(), DataSettings(_env_file=None), symbols=[])


def test_broker_check_outcomes() -> None:
    ok = broker_check(SimulatedBroker(clock=lambda: T0, cash=D(500)), live=False)
    assert ok.ok
    assert ok.cash == D(500)
    assert "OK" in format_check(ok)
    risky = SimulatedBroker(clock=lambda: T0, permissions=KeyPermissions(True, True, "transfers"))
    bad = broker_check(risky, live=False)
    assert not bad.ok
    assert bad.detail.startswith("refused")
    assert "FAILED" in format_check(bad)
    down = SimulatedBroker(clock=lambda: T0, fail_next=[BrokerUnavailableError("down")])
    assert broker_check(down, live=True).detail == "broker unreachable: down"
    assert "LIVE" in format_check(broker_check(down, live=True))


def test_transfer_recorder_stores_transfers_and_passes_everything_on() -> None:
    rows: list[tuple[object, ...]] = []

    class Log:
        def record(self, *args: object) -> None:
            rows.append(args)

    inner = RecordingEvents()
    rec = TransferRecorder(inner, Log(), "alpaca", "USD", lambda: T0)
    rec.emit("external_transfer", {"kind": "withdrawal", "amount": "50"})
    rec.emit("external_transfer", {"kind": "deposit", "amount": "5"})
    rec.emit("order_filled", {})
    assert rows == [
        ("alpaca", D(-50), "USD", T0, "reconciliation"),
        ("alpaca", D(5), "USD", T0, "reconciliation"),
    ]
    assert inner.kinds() == ["external_transfer", "external_transfer", "order_filled"]


def test_cli_broker_check(monkeypatch: pytest.MonkeyPatch) -> None:
    out = io.StringIO()
    code = main(["broker-check"], out=out, broker_factory=lambda: SimulatedBroker(clock=lambda: T0))
    assert code == 0
    assert "broker sim (paper): OK" in out.getvalue()
    risky = SimulatedBroker(clock=lambda: T0, permissions=KeyPermissions(True, True, "x"))
    assert main(["broker-check"], out=io.StringIO(), broker_factory=lambda: risky) == 1
    monkeypatch.setenv("TRADEX_ALPACA_API_KEY_ID", "")
    monkeypatch.setenv("TRADEX_ALPACA_API_SECRET_KEY", "")

    def no_keys() -> SimulatedBroker:
        raise ExecutionConfigError("set the keys")

    out = io.StringIO()
    assert main(["broker-check"], out=out, broker_factory=no_keys) == 2
    assert out.getvalue() == "set the keys\n"
