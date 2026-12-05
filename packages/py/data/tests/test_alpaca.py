import json
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest
from pydantic import SecretStr

from tradex_core.market import AssetClass, InstrumentRef, Timeframe
from tradex_data.adapters.alpaca import AlpacaMarketData
from tradex_data.config import DataSettings
from tradex_data.http import HttpClient
from tradex_data.provider import ConfigurationError, ProviderError

AAPL = InstrumentRef("AAPL", "alpaca", AssetClass.EQUITY)
START = datetime(2026, 1, 2, tzinfo=UTC)
END = datetime(2026, 1, 10, tzinfo=UTC)


def raw_bar(day: int, close: str = "190.25") -> dict[str, object]:
    return {
        "t": f"2026-01-0{day}T05:00:00Z",
        "o": 189.5,
        "h": 191,
        "l": 188.75,
        "c": float(close),
        "v": 1200,
    }


def adapter(pages: list[dict[str, object]], seen: list[httpx.Request]) -> AlpacaMarketData:
    it = iter(pages)

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, text=json.dumps(next(it)))

    return AlpacaMarketData(HttpClient("https://data.test", transport=httpx.MockTransport(handler)))


def test_fetch_bars_paginates_and_requests_adjusted_iex_data() -> None:
    seen: list[httpx.Request] = []
    a = adapter(
        [
            {"bars": {"AAPL": [raw_bar(5)]}, "next_page_token": "abc"},
            {"bars": {"AAPL": [raw_bar(6, "191.5")]}, "next_page_token": None},
        ],
        seen,
    )
    bars = a.fetch_bars(AAPL, Timeframe.D1, START, END)
    assert [b.close for b in bars] == [Decimal("190.25"), Decimal("191.5")]
    assert bars[0].volume == Decimal(1200)
    assert bars[0].ts == datetime(2026, 1, 5, 5, tzinfo=UTC)
    first, second = seen[0].url.params, seen[1].url.params
    assert first["adjustment"] == "all"
    assert first["feed"] == "iex"
    assert first["timeframe"] == "1Day"
    assert first["start"] == "2026-01-02T00:00:00Z"
    assert "page_token" not in first
    assert second["page_token"] == "abc"


def test_fetch_bars_filters_outside_window_and_handles_empty() -> None:
    seen: list[httpx.Request] = []
    a = adapter([{"bars": {"AAPL": [raw_bar(1), raw_bar(5)]}}], seen)
    assert len(a.fetch_bars(AAPL, Timeframe.D1, START, END)) == 1
    assert adapter([{"bars": None}], seen).fetch_bars(AAPL, Timeframe.H1, START, END) == []


def test_malformed_bar_raises_provider_error() -> None:
    a = adapter([{"bars": {"AAPL": [{"t": "2026-01-05T05:00:00Z", "o": 1}]}}], [])
    with pytest.raises(ProviderError, match="malformed"):
        a.fetch_bars(AAPL, Timeframe.D1, START, END)


def test_rejects_naive_times() -> None:
    a = adapter([], [])
    with pytest.raises(ValueError, match="timezone"):
        a.fetch_bars(AAPL, Timeframe.D1, datetime(2026, 1, 1), END)  # noqa: DTZ001


def test_instrument_spec() -> None:
    spec = adapter([], []).instrument_spec(AAPL)
    assert (spec.tick_size, spec.lot_step, spec.quote_currency) == (
        Decimal("0.01"),
        Decimal(1),
        "USD",
    )


def test_fetch_news_paginates() -> None:
    item = {
        "id": 1,
        "headline": "Apple beats",
        "summary": "",
        "source": "benzinga",
        "url": "https://x",
        "symbols": ["AAPL"],
        "created_at": "2026-01-05T13:00:00Z",
    }
    seen: list[httpx.Request] = []
    a = adapter(
        [{"news": [item], "next_page_token": "n"}, {"news": [item | {"id": 2, "summary": None}]}],
        seen,
    )
    news = a.fetch_news(["aapl"], START, END)
    assert [n.id for n in news] == ["1", "2"]
    assert news[0].symbols == ("AAPL",)
    assert seen[0].url.params["symbols"] == "AAPL"
    assert seen[1].url.params["page_token"] == "n"


def test_malformed_news_raises() -> None:
    with pytest.raises(ProviderError, match="news"):
        adapter([{"news": [{"id": 1}]}], []).fetch_news(["AAPL"], START, END)


def test_from_settings_with_keys_sets_headers() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, text='{"bars": {}}')

    settings = DataSettings(
        _env_file=None,
        alpaca_api_key_id=SecretStr("id"),
        alpaca_api_secret_key=SecretStr("secret"),
        alpaca_data_url="https://data.test",
    )
    a = AlpacaMarketData.from_settings(settings, transport=httpx.MockTransport(handler))
    assert a.authenticated
    a.fetch_bars(AAPL, Timeframe.D1, START, END)
    assert seen[0].headers["APCA-API-KEY-ID"] == "id"
    assert seen[0].headers["APCA-API-SECRET-KEY"] == "secret"


def test_string_prices_are_rejected() -> None:
    bad = raw_bar(5) | {"c": "190.25"}
    with pytest.raises(ProviderError, match="malformed"):
        adapter([{"bars": {"AAPL": [bad]}}], []).fetch_bars(AAPL, Timeframe.D1, START, END)


BTC = InstrumentRef("BTC/USD", "alpaca", AssetClass.CRYPTO)


def routed(routes: dict[str, object], seen: list[httpx.Request]) -> httpx.MockTransport:
    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, text=json.dumps(routes[req.url.raw_path.decode().split("?")[0]]))

    return httpx.MockTransport(handler)


def test_crypto_bars_use_crypto_endpoint_without_stock_params() -> None:
    seen: list[httpx.Request] = []
    raw = {
        "t": "2026-01-05T00:00:00Z",
        "o": 59862.7385,
        "h": 60205.0285,
        "l": 58888,
        "c": 59326.2275,
        "v": 1.50148261,
    }
    data = HttpClient(
        "https://data.test",
        transport=routed({"/v1beta3/crypto/us/bars": {"bars": {"BTC/USD": [raw]}}}, seen),
    )
    bars = AlpacaMarketData(data, authenticated=False).fetch_bars(BTC, Timeframe.D1, START, END)
    assert bars[0].close == Decimal("59326.2275")
    assert bars[0].low == Decimal(58888)
    params = seen[0].url.params
    assert params["symbols"] == "BTC/USD"
    assert "adjustment" not in params
    assert "feed" not in params


def test_stock_bars_need_keys() -> None:
    a = AlpacaMarketData(HttpClient("https://data.test"), authenticated=False)
    with pytest.raises(ConfigurationError, match="Alpaca keys"):
        a.fetch_bars(AAPL, Timeframe.D1, START, END)


def test_crypto_spec_from_trading_assets_endpoint() -> None:
    seen: list[httpx.Request] = []
    asset = {
        "symbol": "BTC/USD",
        "class": "crypto",
        "price_increment": "1",
        "min_trade_increment": "0.000000001",
        "min_order_size": "0.0001",
    }
    trading = HttpClient(
        "https://paper.test", transport=routed({"/v2/assets/BTC%2FUSD": asset}, seen)
    )
    a = AlpacaMarketData(HttpClient("https://data.test"), trading=trading)
    spec = a.instrument_spec(BTC)
    assert (spec.tick_size, spec.lot_step, spec.min_qty) == (
        Decimal(1),
        Decimal("0.000000001"),
        Decimal("0.0001"),
    )
    assert spec.min_notional is None
    assert spec.quote_currency == "USD"


def test_crypto_spec_needs_keys_and_valid_payload() -> None:
    with pytest.raises(ConfigurationError, match="trading rules"):
        AlpacaMarketData(HttpClient("https://data.test")).instrument_spec(BTC)
    trading = HttpClient(
        "https://paper.test", transport=routed({"/v2/assets/BTC%2FUSD": {"symbol": "BTC/USD"}}, [])
    )
    with pytest.raises(ProviderError, match="asset"):
        AlpacaMarketData(HttpClient("https://data.test"), trading=trading).instrument_spec(BTC)


def test_fx_is_rejected() -> None:
    eurusd = InstrumentRef("EUR/USD", "alpaca", AssetClass.FX)
    with pytest.raises(ValueError, match="equities and crypto"):
        AlpacaMarketData(HttpClient("https://data.test")).fetch_bars(
            eurusd, Timeframe.D1, START, END
        )


def test_from_settings_without_keys_serves_crypto_only() -> None:
    seen: list[httpx.Request] = []
    a = AlpacaMarketData.from_settings(
        DataSettings(_env_file=None, alpaca_data_url="https://data.test"),
        transport=routed({"/v1beta3/crypto/us/bars": {"bars": {}}}, seen),
    )
    assert a.fetch_bars(BTC, Timeframe.D1, START, END) == []
    assert "APCA-API-KEY-ID" not in seen[0].headers
    with pytest.raises(ConfigurationError):
        a.fetch_bars(AAPL, Timeframe.D1, START, END)
    with pytest.raises(ConfigurationError):
        a.instrument_spec(BTC)


def test_latest_price_for_stocks_and_crypto() -> None:
    seen: list[httpx.Request] = []
    a = adapter(
        [
            {"symbol": "AAPL", "trade": {"p": 191.37, "t": "2026-01-05T15:30:00.123Z"}},
            {"trades": {"BTC/USD": {"p": 50123.5, "t": "2026-01-05T15:30:01Z"}}},
        ],
        seen,
    )
    price, at = a.latest_price(AAPL)
    assert price == Decimal("191.37")
    assert at.tzinfo is not None
    assert seen[0].url.path == "/v2/stocks/AAPL/trades/latest"
    assert seen[0].url.params["feed"] == "iex"
    btc = InstrumentRef("BTC/USD", "alpaca", AssetClass.CRYPTO)
    assert a.latest_price(btc)[0] == Decimal("50123.5")
    assert seen[1].url.params["symbols"] == "BTC/USD"


def test_latest_price_errors() -> None:
    a = adapter([{"trades": {}}], [])
    with pytest.raises(ProviderError, match="no latest trade"):
        a.latest_price(InstrumentRef("BTC/USD", "alpaca", AssetClass.CRYPTO))
    no_keys = AlpacaMarketData(HttpClient("https://data.test"), authenticated=False)
    with pytest.raises(ConfigurationError):
        no_keys.latest_price(AAPL)
