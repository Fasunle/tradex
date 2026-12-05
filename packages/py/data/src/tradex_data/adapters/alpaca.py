"""Alpaca market data for US stocks/ETFs (https://docs.alpaca.markets/reference/stockbars).

- Bars are requested with ``adjustment=all`` (split + dividend adjusted). Past values change after
  a corporate action; the ingestor detects that and refreshes the history.
- Free accounts use the IEX feed (enough for daily bars on liquid names, ai-docs/03 §3).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from tradex_core.market import AssetClass, Bar, InstrumentRef, InstrumentSpec, Timeframe
from tradex_data.config import DataSettings
from tradex_data.http import HttpClient
from tradex_data.provider import ConfigurationError, ProviderError

VENUE = "alpaca"
_TIMEFRAMES = {Timeframe.M15: "15Min", Timeframe.H1: "1Hour", Timeframe.D1: "1Day"}
_PAGE_LIMIT = 10_000
_NEWS_LIMIT = 50


@dataclass(frozen=True, slots=True)
class NewsItem:
    id: str
    headline: str
    summary: str
    source: str
    url: str
    symbols: tuple[str, ...]
    created_at: datetime


class AlpacaMarketData:
    venue = VENUE

    def __init__(self, http: HttpClient, feed: str = "iex") -> None:
        self._http = http
        self._feed = feed

    @classmethod
    def from_settings(cls, settings: DataSettings, **http_kwargs: Any) -> AlpacaMarketData:
        if settings.alpaca_api_key_id is None or settings.alpaca_api_secret_key is None:
            raise ConfigurationError(
                "Alpaca keys missing: set TRADEX_ALPACA_API_KEY_ID and TRADEX_ALPACA_API_SECRET_KEY"
            )
        headers = {
            "APCA-API-KEY-ID": settings.alpaca_api_key_id.get_secret_value(),
            "APCA-API-SECRET-KEY": settings.alpaca_api_secret_key.get_secret_value(),
        }
        http = HttpClient(settings.alpaca_data_url, headers=headers, **http_kwargs)
        return cls(http, feed=settings.alpaca_feed)

    def fetch_bars(
        self, ref: InstrumentRef, timeframe: Timeframe, start: datetime, end: datetime
    ) -> list[Bar]:
        _check_ref(ref)
        params: dict[str, Any] = {
            "symbols": ref.symbol,
            "timeframe": _TIMEFRAMES[timeframe],
            "start": _iso(start),
            "end": _iso(end),
            "adjustment": "all",
            "feed": self._feed,
            "limit": _PAGE_LIMIT,
            "sort": "asc",
        }
        bars: list[Bar] = []
        while True:
            payload = self._http.get_json("/v2/stocks/bars", params)
            for raw in (payload.get("bars") or {}).get(ref.symbol, []):
                bar = _bar(raw)
                if start <= bar.ts < end:
                    bars.append(bar)
            token = payload.get("next_page_token")
            if not token:
                return bars
            params = {**params, "page_token": token}

    def instrument_spec(self, ref: InstrumentRef) -> InstrumentSpec:
        """US equities trade in $0.01 ticks (stocks >= $1) and whole shares by default."""
        _check_ref(ref)
        return InstrumentSpec(ref, "USD", Decimal("0.01"), Decimal(1), None)

    def fetch_news(self, symbols: list[str], start: datetime, end: datetime) -> list[NewsItem]:
        params: dict[str, Any] = {
            "symbols": ",".join(s.upper() for s in symbols),
            "start": _iso(start),
            "end": _iso(end),
            "limit": _NEWS_LIMIT,
            "sort": "asc",
        }
        items: list[NewsItem] = []
        while True:
            payload = self._http.get_json("/v1beta1/news", params)
            items.extend(_news(raw) for raw in payload.get("news", []))
            token = payload.get("next_page_token")
            if not token:
                return items
            params = {**params, "page_token": token}


def _check_ref(ref: InstrumentRef) -> None:
    if ref.asset_class is not AssetClass.EQUITY:
        raise ValueError(f"Alpaca adapter handles equities only, got {ref}")


def _iso(ts: datetime) -> str:
    if ts.tzinfo is None:
        raise ValueError("timestamps must be timezone-aware")
    return ts.isoformat().replace("+00:00", "Z")


def _parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _bar(raw: dict[str, Any]) -> Bar:
    try:
        # JSON numbers arrive as int or Decimal (parse_float=Decimal); Bar validates both.
        return Bar(
            ts=_parse_ts(raw["t"]),
            open=raw["o"],
            high=raw["h"],
            low=raw["l"],
            close=raw["c"],
            volume=raw["v"],
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ProviderError(f"malformed Alpaca bar: {raw!r}") from exc


def _news(raw: dict[str, Any]) -> NewsItem:
    try:
        return NewsItem(
            id=str(raw["id"]),
            headline=raw["headline"],
            summary=raw.get("summary") or "",
            source=raw.get("source") or "",
            url=raw.get("url") or "",
            symbols=tuple(raw.get("symbols") or ()),
            created_at=_parse_ts(raw["created_at"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ProviderError(f"malformed Alpaca news item: {raw!r}") from exc
