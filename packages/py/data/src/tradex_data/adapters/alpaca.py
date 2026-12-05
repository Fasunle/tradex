"""Alpaca market data for US stocks/ETFs and crypto (https://docs.alpaca.markets/reference).

- Stock bars use ``adjustment=all`` (split + dividend adjusted). Past values change after a
  corporate action; the ingestor detects that and refreshes the history. Stocks need API keys.
- Crypto bars (``/v1beta3/crypto/us/bars``) need no keys. Crypto trading rules come from the
  trading API (``GET /v2/assets``), which does: without keys ``instrument_spec`` raises
  ``ConfigurationError`` and rules are never guessed (spec 002, change 1).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import quote

from tradex_core.market import AssetClass, Bar, InstrumentRef, InstrumentSpec, Timeframe
from tradex_data.config import DataSettings
from tradex_data.http import HttpClient
from tradex_data.provider import ConfigurationError, ProviderError

VENUE = "alpaca"
_TIMEFRAMES = {Timeframe.M15: "15Min", Timeframe.H1: "1Hour", Timeframe.D1: "1Day"}
_BAR_PATHS = {AssetClass.EQUITY: "/v2/stocks/bars", AssetClass.CRYPTO: "/v1beta3/crypto/us/bars"}
_PAGE_LIMIT = 10_000
_NEWS_LIMIT = 50
_KEYS_HINT = "set TRADEX_ALPACA_API_KEY_ID and TRADEX_ALPACA_API_SECRET_KEY"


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

    def __init__(
        self,
        http: HttpClient,
        *,
        trading: HttpClient | None = None,
        feed: str = "iex",
        authenticated: bool = True,
    ) -> None:
        self._http = http
        self._trading = trading
        self._feed = feed
        self.authenticated = authenticated

    @classmethod
    def from_settings(cls, settings: DataSettings, **http_kwargs: Any) -> AlpacaMarketData:
        """Keys are optional: without them only crypto bars are available."""
        key_id, secret = settings.alpaca_api_key_id, settings.alpaca_api_secret_key
        if key_id is None or secret is None:
            return cls(
                HttpClient(settings.alpaca_data_url, **http_kwargs),
                feed=settings.alpaca_feed,
                authenticated=False,
            )
        headers = {
            "APCA-API-KEY-ID": key_id.get_secret_value(),
            "APCA-API-SECRET-KEY": secret.get_secret_value(),
        }
        return cls(
            HttpClient(settings.alpaca_data_url, headers=headers, **http_kwargs),
            trading=HttpClient(settings.alpaca_trading_url, headers=headers, **http_kwargs),
            feed=settings.alpaca_feed,
        )

    def fetch_bars(
        self, ref: InstrumentRef, timeframe: Timeframe, start: datetime, end: datetime
    ) -> list[Bar]:
        path = _bar_path(ref)
        params: dict[str, Any] = {
            "symbols": ref.symbol,
            "timeframe": _TIMEFRAMES[timeframe],
            "start": _iso(start),
            "end": _iso(end),
            "limit": _PAGE_LIMIT,
            "sort": "asc",
        }
        if ref.asset_class is AssetClass.EQUITY:
            if not self.authenticated:
                raise ConfigurationError(f"Alpaca keys needed for stock data: {_KEYS_HINT}")
            params |= {"adjustment": "all", "feed": self._feed}
        bars: list[Bar] = []
        while True:
            payload = self._http.get_json(path, params)
            for raw in (payload.get("bars") or {}).get(ref.symbol, []):
                bar = _bar(raw)
                if start <= bar.ts < end:
                    bars.append(bar)
            token = payload.get("next_page_token")
            if not token:
                return bars
            params = {**params, "page_token": token}

    def latest_price(self, ref: InstrumentRef) -> tuple[Decimal, datetime]:
        """Latest trade price and its time (stocks need keys; crypto doesn't)."""
        if ref.asset_class is AssetClass.EQUITY:
            if not self.authenticated:
                raise ConfigurationError(f"Alpaca keys needed for stock data: {_KEYS_HINT}")
            path, params = f"/v2/stocks/{quote(ref.symbol)}/trades/latest", {"feed": self._feed}
            trade: Any = (self._http.get_json(path, params) or {}).get("trade")
        else:
            payload = self._http.get_json(
                "/v1beta3/crypto/us/latest/trades", {"symbols": ref.symbol}
            )
            trade = (payload.get("trades") or {}).get(ref.symbol)
        try:
            return Decimal(str(trade["p"])), _parse_ts(trade["t"])
        except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
            raise ProviderError(f"no latest trade for {ref}: {trade!r}") from exc

    def instrument_spec(self, ref: InstrumentRef) -> InstrumentSpec:
        _bar_path(ref)  # validates the asset class
        if ref.asset_class is AssetClass.EQUITY:
            # US equities trade in $0.01 ticks (stocks >= $1) and whole shares by default.
            return InstrumentSpec(ref, "USD", Decimal("0.01"), Decimal(1), None)
        if self._trading is None:
            raise ConfigurationError(f"Alpaca keys needed for crypto trading rules: {_KEYS_HINT}")
        asset = self._trading.get_json(f"/v2/assets/{quote(ref.symbol, safe='')}")
        try:
            return InstrumentSpec(
                ref,
                quote_currency=ref.symbol.split("/")[1],
                tick_size=_exact(asset["price_increment"]),
                lot_step=_exact(asset["min_trade_increment"]),
                min_notional=None,
                min_qty=_exact(asset["min_order_size"]),
            )
        except (KeyError, IndexError, TypeError, ValueError, InvalidOperation) as exc:
            raise ProviderError(f"malformed Alpaca asset for {ref}: {asset!r}") from exc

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


def _bar_path(ref: InstrumentRef) -> str:
    try:
        return _BAR_PATHS[ref.asset_class]
    except KeyError:
        raise ValueError(f"Alpaca adapter handles equities and crypto, got {ref}") from None


def _exact(value: Any) -> Decimal:
    # Alpaca sends these as strings ("0.000000001"); JSON numbers are already Decimal.
    return Decimal(str(value))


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
