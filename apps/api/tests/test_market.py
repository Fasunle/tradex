"""Public crypto market data (spec 012 D1): no keys, cache, size cap, fail as unavailable."""

import json
from datetime import timedelta
from decimal import Decimal

import httpx
import pytest

from tradex_api.market import (
    MAX_BYTES,
    MarketDataUnavailableError,
    PublicCryptoData,
)
from tradex_api.testing import T0
from tradex_core.clock import FixedClock

D = Decimal


class Recorder:
    def __init__(self, body: object, status: int = 200, raw: bytes | None = None) -> None:
        self.body, self.status, self.raw = body, status, raw
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        content = self.raw if self.raw is not None else json.dumps(self.body).encode()
        return httpx.Response(self.status, content=content)


def client(rec: Recorder) -> tuple[PublicCryptoData, FixedClock]:
    clock = FixedClock(T0)
    return PublicCryptoData(clock, transport=httpx.MockTransport(rec)), clock


BARS = {
    "bars": {
        "BTC/USD": [
            {"t": "2026-12-07T14:00:00Z", "o": 100.5, "h": 101, "l": 99, "c": 100, "v": 1.25},
            {"t": "2026-12-07T14:15:00Z", "o": 100, "h": 102, "l": 100, "c": 101.5, "v": 0.5},
        ]
    },
    "next_page_token": None,
}


def test_candles_send_no_keys_and_parse_exact_decimals() -> None:
    rec = Recorder(BARS)
    data, _ = client(rec)
    candles = data.candles("BTC/USD", "15m")
    (req,) = rec.requests
    assert req.url.path == "/v1beta3/crypto/us/bars"
    assert req.url.params["symbols"] == "BTC/USD"
    assert req.url.params["timeframe"] == "15Min"
    assert req.url.params["sort"] == "desc"
    assert not {"authorization", "apca-api-key-id", "apca-api-secret-key"} & {
        k.lower() for k in req.headers
    }
    assert [c.close for c in candles] == [D(100), D("101.5")]  # oldest first for the chart
    assert candles[0].open == D("100.5")
    assert candles[0].volume == D("1.25")


def test_hourly_timeframe() -> None:
    rec = Recorder(BARS)
    data, _ = client(rec)
    data.candles("BTC/USD", "1h")
    assert rec.requests[0].url.params["timeframe"] == "1Hour"


def test_book_is_capped_at_20_levels_each_side() -> None:
    levels = [{"p": 100 + i, "s": 1} for i in range(30)]
    rec = Recorder(
        {"orderbooks": {"BTC/USD": {"t": "2026-12-07T14:00:00Z", "b": levels, "a": levels}}}
    )
    data, _ = client(rec)
    book = data.book("BTC/USD")
    assert rec.requests[0].url.path == "/v1beta3/crypto/us/latest/orderbooks"
    assert len(book.bids) == len(book.asks) == 20
    assert book.bids[0].price == D(129)  # best bid first
    assert book.asks[0].price == D(100)  # best ask first


def test_trades_newest_first() -> None:
    rec = Recorder(
        {
            "trades": {
                "BTC/USD": [
                    {"t": "2026-12-07T14:00:01Z", "p": 100, "s": 0.1, "tks": "B"},
                    {"t": "2026-12-07T14:00:02Z", "p": 101, "s": 0.2, "tks": "S"},
                    {"t": "2026-12-07T14:00:03Z", "p": 102, "s": 0.3},
                ]
            }
        }
    )
    data, _ = client(rec)
    trades = data.trades("BTC/USD")
    assert [t.price for t in trades] == [D(102), D(101), D(100)]
    assert [t.side for t in trades] == [None, "sell", "buy"]
    assert rec.requests[0].url.params["limit"] == "50"


def test_results_are_cached_for_two_seconds() -> None:
    rec = Recorder(BARS)
    data, clock = client(rec)
    data.candles("BTC/USD", "15m")
    clock.advance(timedelta(seconds=1))
    data.candles("BTC/USD", "15m")
    assert len(rec.requests) == 1
    data.candles("BTC/USD", "1h")  # a different request
    assert len(rec.requests) == 2
    clock.advance(timedelta(seconds=2))
    data.candles("BTC/USD", "15m")
    assert len(rec.requests) == 3


@pytest.mark.parametrize(
    "rec",
    [
        Recorder({}, status=500),
        Recorder({}, status=429),
        Recorder(None, raw=b"not json"),
        Recorder(None, raw=b"x" * (MAX_BYTES + 1)),
        Recorder({"bars": {"BTC/USD": [{"t": "nope"}]}}),
        Recorder({"bars": "x"}),
        Recorder([1, 2]),
    ],
)
def test_anything_odd_is_unavailable(rec: Recorder) -> None:
    data, _ = client(rec)
    with pytest.raises(MarketDataUnavailableError):
        data.candles("BTC/USD", "15m")


def test_network_errors_are_unavailable() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    data = PublicCryptoData(FixedClock(T0), transport=httpx.MockTransport(boom))
    with pytest.raises(MarketDataUnavailableError):
        data.book("BTC/USD")


def test_missing_symbol_gives_empty_results() -> None:
    data, _ = client(Recorder({"bars": {}, "orderbooks": {}, "trades": {}}))
    assert data.candles("ETH/USD", "15m") == []
    assert data.trades("ETH/USD") == []
    book = data.book("ETH/USD")
    assert (book.at, book.bids, book.asks) == (None, [], [])


def test_rate_limit_per_session() -> None:
    data, clock = client(Recorder(BARS))
    assert all(data.allow("s1") for _ in range(data.per_minute))
    assert not data.allow("s1")
    assert data.allow("s2")
    clock.advance(timedelta(minutes=1))
    assert data.allow("s1")
