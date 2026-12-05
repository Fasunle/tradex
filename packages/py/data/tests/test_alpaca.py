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


def test_rejects_non_equity_and_naive_times() -> None:
    a = adapter([], [])
    with pytest.raises(ValueError, match="equities only"):
        a.fetch_bars(
            InstrumentRef("BTC/USD", "alpaca", AssetClass.CRYPTO), Timeframe.D1, START, END
        )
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


def test_from_settings_requires_keys_and_sets_headers() -> None:
    with pytest.raises(ConfigurationError, match="Alpaca keys"):
        AlpacaMarketData.from_settings(DataSettings(_env_file=None))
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
    a.fetch_bars(AAPL, Timeframe.D1, START, END)
    assert seen[0].headers["APCA-API-KEY-ID"] == "id"
    assert seen[0].headers["APCA-API-SECRET-KEY"] == "secret"


def test_string_prices_are_rejected() -> None:
    bad = raw_bar(5) | {"c": "190.25"}
    with pytest.raises(ProviderError, match="malformed"):
        adapter([{"bars": {"AAPL": [bad]}}], []).fetch_bars(AAPL, Timeframe.D1, START, END)
