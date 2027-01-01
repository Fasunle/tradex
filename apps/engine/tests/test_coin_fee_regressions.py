"""The test trade of 2026-12-31 through the engine's own wiring (spec 020)."""

import io
import json
from decimal import Decimal
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy.engine import Engine

from tradex_capital.book import Approval, CapitalBook
from tradex_core.clock import FixedClock
from tradex_core.settings import Settings
from tradex_data.config import DataSettings
from tradex_engine import engine_cli
from tradex_engine.cli import main
from tradex_engine.engine_cli import EngineDeps
from tradex_engine.execution_store import SqlLedgerStore
from tradex_engine.execution_wiring import build_broker
from tradex_engine.testing import TUESDAY, Feed, make_db, seed
from tradex_execution.broker import Broker
from tradex_execution.testing import RecordingEvents

D = Decimal
KEYS = DataSettings(
    alpaca_api_key_id=SecretStr("kid"), alpaca_api_secret_key=SecretStr("secret"), _env_file=None
)


def alpaca(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path == "/v2/positions":
        return httpx.Response(200, json=[{"symbol": "BTCUSD", "qty": "0.000391008"}])
    if path == "/v2/account":
        row = {"cash": "99980", "equity": "100000", "status": "ACTIVE", "currency": "USD"}
        return httpx.Response(200, json=row)
    return httpx.Response(200, content=json.dumps([]))


class NoJobs:
    def add_job(self, *_a: object, **_k: object) -> None: ...

    def start(self) -> None: ...

    def shutdown(self, *_a: object, **_k: object) -> None: ...


def test_the_running_engine_knows_alpacas_name_for_every_coin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It was started without the coin list, so BTCUSD never matched BTC/USD."""
    db: Engine = make_db()
    seed(db)
    book = CapitalBook("alpaca", "USD")
    book.deposit(D(10_000), TUESDAY)
    book.approve_to_trading(D(10_000), TUESDAY, Approval("me", True))
    SqlLedgerStore(db).save_new(book.ledger, "alpaca")
    built: list[Broker] = []

    def build(settings: Settings, data: DataSettings, **kwargs: Any) -> Broker:
        broker = build_broker(settings, KEYS, transport=httpx.MockTransport(alpaca), **kwargs)
        built.append(broker)
        return broker

    monkeypatch.setattr(engine_cli, "build_broker", build)
    deps = EngineDeps(prices=Feed, scheduler=NoJobs, events=lambda _s, _c: RecordingEvents())
    out = io.StringIO()
    code = main(
        ["run"], engine_factory=lambda: db, out=out, clock=FixedClock(TUESDAY), engine_deps=deps
    )
    assert code == 0, out.getvalue()
    assert built[0].positions() == {"BTC/USD": D("0.000391008")}
