"""``/market/crypto…`` (spec 012 D1): allow-list, daily bars from our store, 503 and 429."""

import json
from datetime import timedelta
from decimal import Decimal

import httpx
import pytest

from tradex_api.market import PublicCryptoData
from tradex_api.testing import T0, Rig
from tradex_core.market import AssetClass, Bar, InstrumentRef, InstrumentSpec, Timeframe
from tradex_db.bar_store import SqlBarStore

D = Decimal
BTC = InstrumentRef("BTC/USD", "alpaca", AssetClass.CRYPTO)
SPY = InstrumentRef("SPY", "alpaca", AssetClass.EQUITY)
UPSTREAM = {
    "bars": {
        "BTC/USD": [{"t": "2026-12-07T14:00:00Z", "o": 1, "h": 2, "l": 0.5, "c": 1.5, "v": 3}]
    },
    "orderbooks": {
        "BTC/USD": {
            "t": "2026-12-07T14:00:00Z",
            "b": [{"p": 99, "s": 1}],
            "a": [{"p": 101, "s": 2}],
        }
    },
    "trades": {"BTC/USD": [{"t": "2026-12-07T14:00:00Z", "p": 100, "s": 0.5, "tks": "B"}]},
}


def upstream(status: int = 200) -> httpx.MockTransport:
    return httpx.MockTransport(
        lambda request: httpx.Response(status, content=json.dumps(UPSTREAM).encode())
    )


@pytest.fixture
def market(signed_in: Rig) -> Rig:
    store = SqlBarStore(signed_in.db)
    for ref in (BTC, SPY):
        store.ensure_instrument(ref, InstrumentSpec(ref, "USD", D("0.01"), D(1), None))
    day = T0.replace(hour=0, minute=0, second=0) - timedelta(days=2)
    store.upsert_bars(
        BTC,
        Timeframe.D1,
        [Bar(day + timedelta(days=i), D(100), D(110), D(90), D(105 + i), D(7)) for i in range(2)],
    )
    signed_in.ctx.market = PublicCryptoData(signed_in.clock, transport=upstream())
    return signed_in


def test_needs_a_session(rig: Rig) -> None:
    for path in ("/market/crypto", "/market/crypto/BTC-USD/book"):
        assert rig.client.get(path).status_code == 401


def test_symbols_are_the_crypto_instruments(market: Rig) -> None:
    assert market.client.get("/market/crypto").json() == ["BTC/USD"]


def test_intraday_candles_book_and_trades(market: Rig) -> None:
    c = market.client
    (candle,) = c.get("/market/crypto/BTC-USD/candles", params={"tf": "15m"}).json()
    assert (candle["open"], candle["close"], candle["volume"]) == ("1", "1.5", "3")
    book = c.get("/market/crypto/BTC-USD/book").json()
    assert book["bids"] == [{"price": "99", "size": "1"}]
    assert book["asks"] == [{"price": "101", "size": "2"}]
    (trade,) = c.get("/market/crypto/BTC-USD/trades").json()
    assert (trade["price"], trade["side"]) == ("100", "buy")


def test_daily_candles_come_from_stored_bars(market: Rig) -> None:
    rows = market.client.get("/market/crypto/BTC-USD/candles", params={"tf": "1d"}).json()
    assert [r["close"] for r in rows] == ["105", "106"]


@pytest.mark.parametrize(
    ("path", "code"),
    [
        ("/market/crypto/ETH-USD/book", 404),  # not tracked
        ("/market/crypto/SPY-USD/book", 404),  # not crypto
        ("/market/crypto/btc-usd/book", 422),  # malformed
        ("/market/crypto/BTC-USD/candles?tf=5m", 422),
    ],
)
def test_only_tracked_crypto_symbols(market: Rig, path: str, code: int) -> None:
    assert market.client.get(path).status_code == code


def test_upstream_trouble_is_503(market: Rig) -> None:
    market.ctx.market = PublicCryptoData(market.clock, transport=upstream(500))
    for path in ("candles", "book", "trades"):
        r = market.client.get(f"/market/crypto/BTC-USD/{path}")
        assert r.status_code == 503
        assert r.json()["detail"].startswith("market data unavailable")
    market.ctx.market = None
    assert market.client.get("/market/crypto/BTC-USD/book").status_code == 503


def test_polling_is_rate_limited_per_session(market: Rig) -> None:
    market.ctx.market = PublicCryptoData(market.clock, transport=upstream(), per_minute=2)
    codes = [market.client.get("/market/crypto/BTC-USD/book").status_code for _ in range(3)]
    assert codes == [200, 200, 429]
