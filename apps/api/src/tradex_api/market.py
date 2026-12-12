"""Public crypto market data for the dashboard's crypto screen (spec 012 D1).

The API fetches Alpaca's *public* crypto endpoints itself. Rules (ai-docs/08):

- **No keys, ever.** This client is built with no auth headers and never reads settings that
  hold them; the API still never imports ``tradex_data``'s keyed clients. A test asserts that no
  Authorization or APCA header is sent.
- Symbols come from the ``instruments`` allow-list (checked by the router before calling here).
- Every result is cached for 2 s, so any number of open tabs cost one upstream call per 2 s.
- Responses over ``MAX_BYTES`` are refused; anything odd (HTTP error, bad JSON, bad row, network
  error) raises :class:`MarketDataUnavailableError`, which the router turns into a 503.
- A per-session rate limit caps polling.

The data is shown, never traded on: the engine has its own feeds. Prices are exact ``Decimal``
(parsed from the JSON text), sized to fit the dashboard.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Final, Literal, TypeVar

import httpx

from tradex_api.context import RateLimiter
from tradex_core.clock import Clock

BASE_URL: Final = "https://data.alpaca.markets"
MAX_BYTES: Final = 1_000_000
TTL: Final = timedelta(seconds=2)
TIMEOUT_S: Final = 5.0
BOOK_LEVELS: Final = 20
TRADES: Final = 50
CANDLES: Final = 300
PER_MINUTE: Final = 180  # three panels every 2 s is 90 a minute; leave room for a second tab
Intraday = Literal["15m", "1h"]
_TIMEFRAMES: Final = {"15m": "15Min", "1h": "1Hour"}
_SIDES: Final = {"B": "buy", "S": "sell"}

T = TypeVar("T")


class MarketDataUnavailableError(RuntimeError):
    """Upstream market data failed or looked wrong; show "market data unavailable"."""


@dataclass(frozen=True, slots=True)
class Candle:
    at: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal


@dataclass(frozen=True, slots=True)
class Level:
    price: Decimal
    size: Decimal


@dataclass(frozen=True, slots=True)
class Book:
    at: datetime | None
    bids: list[Level]  # best (highest) first
    asks: list[Level]  # best (lowest) first


@dataclass(frozen=True, slots=True)
class Tick:
    at: datetime
    price: Decimal
    size: Decimal
    side: str | None  # the taker's side, when Alpaca says


def _ts(raw: Any) -> datetime:
    return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))


def _dec(raw: Any) -> Decimal:
    if isinstance(raw, bool) or not isinstance(raw, int | float | str | Decimal):
        raise TypeError(f"not a number: {raw!r}")
    return Decimal(str(raw))


class PublicCryptoData:
    """Keyless client for Alpaca's public crypto data, with a 2 s cache."""

    def __init__(
        self,
        clock: Clock,
        *,
        transport: httpx.BaseTransport | None = None,
        base_url: str = BASE_URL,
        per_minute: int = PER_MINUTE,
    ) -> None:
        self._clock = clock
        # Deliberately no headers beyond Accept: there is nothing secret to send.
        self._http = httpx.Client(
            base_url=base_url,
            transport=transport,
            timeout=TIMEOUT_S,
            headers={"Accept": "application/json"},
            follow_redirects=False,
        )
        self._cache: dict[str, tuple[datetime, Any]] = {}
        self._lock = threading.Lock()
        self.per_minute = per_minute
        self._limiter = RateLimiter(per_minute)

    def allow(self, session_key: str) -> bool:
        """Per-session polling budget (sliding minute)."""
        with self._lock:
            return self._limiter.allow(session_key, self._clock.now())

    def _get(self, path: str, params: dict[str, str], parse: Callable[[Any], T]) -> T:
        key = path + "?" + "&".join(f"{k}={v}" for k, v in sorted(params.items()))
        now = self._clock.now()
        with self._lock:
            hit = self._cache.get(key)
            if hit is not None and hit[0] > now:
                cached: T = hit[1]
                return cached
        try:
            with self._http.stream("GET", path, params=params) as response:
                if response.status_code != httpx.codes.OK:
                    raise MarketDataUnavailableError(f"upstream answered {response.status_code}")
                body = bytearray()
                for chunk in response.iter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        raise MarketDataUnavailableError("upstream response too large")
            value = parse(json.loads(body))
        except MarketDataUnavailableError:
            raise
        except (
            httpx.HTTPError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            InvalidOperation,
        ) as exc:
            raise MarketDataUnavailableError(
                f"market data unavailable: {type(exc).__name__}"
            ) from exc
        with self._lock:
            self._cache = {k: v for k, v in self._cache.items() if v[0] > now}  # stay small
            self._cache[key] = (now + TTL, value)
        return value

    def candles(self, symbol: str, timeframe: Intraday) -> list[Candle]:
        """The latest ``CANDLES`` bars, oldest first."""

        def parse(payload: Any) -> list[Candle]:
            rows = payload["bars"].get(symbol) or []
            out = [
                Candle(
                    _ts(r["t"]),
                    _dec(r["o"]),
                    _dec(r["h"]),
                    _dec(r["l"]),
                    _dec(r["c"]),
                    _dec(r["v"]),
                )
                for r in rows
            ]
            return sorted(out, key=lambda c: c.at)

        params = {
            "symbols": symbol,
            "timeframe": _TIMEFRAMES[timeframe],
            "limit": str(CANDLES),
            "sort": "desc",
        }
        return self._get("/v1beta3/crypto/us/bars", params, parse)

    def book(self, symbol: str) -> Book:
        """The top ``BOOK_LEVELS`` levels each side."""

        def parse(payload: Any) -> Book:
            raw = payload["orderbooks"].get(symbol)
            if not raw:
                return Book(None, [], [])
            bids = sorted(
                (Level(_dec(x["p"]), _dec(x["s"])) for x in raw["b"]), key=lambda lv: -lv.price
            )
            asks = sorted(
                (Level(_dec(x["p"]), _dec(x["s"])) for x in raw["a"]), key=lambda lv: lv.price
            )
            return Book(_ts(raw["t"]), bids[:BOOK_LEVELS], asks[:BOOK_LEVELS])

        return self._get("/v1beta3/crypto/us/latest/orderbooks", {"symbols": symbol}, parse)

    def trades(self, symbol: str) -> list[Tick]:
        """The latest ``TRADES`` trades, newest first."""

        def parse(payload: Any) -> list[Tick]:
            rows = payload["trades"].get(symbol) or []
            out = [
                Tick(_ts(r["t"]), _dec(r["p"]), _dec(r["s"]), _SIDES.get(r.get("tks", "")))
                for r in rows
            ]
            return sorted(out, key=lambda t: t.at, reverse=True)[:TRADES]

        params = {"symbols": symbol, "limit": str(TRADES), "sort": "desc"}
        return self._get("/v1beta3/crypto/us/trades", params, parse)


__all__ = [
    "MAX_BYTES",
    "Book",
    "Candle",
    "Level",
    "MarketDataUnavailableError",
    "PublicCryptoData",
    "Tick",
]
