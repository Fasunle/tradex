"""Crypto OHLCV through CCXT, public endpoints only (no API keys, ai-docs/03 §3).

CCXT returns floats. They are converted with ``Decimal(str(x))`` here, at the boundary, so the
rest of the system only ever sees ``Decimal`` (spec 002).
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Protocol

from tradex_core.market import AssetClass, Bar, InstrumentRef, InstrumentSpec, Timeframe
from tradex_data.provider import ConfigurationError, ProviderError

# ccxt precision modes (ccxt.DECIMAL_PLACES / ccxt.TICK_SIZE); copied so tests need no ccxt import.
_DECIMAL_PLACES = 2
_TICK_SIZE = 4
_PAGE_LIMIT = 720


class Exchange(Protocol):
    """The slice of a ccxt exchange this adapter uses (lets tests pass a fake)."""

    id: str
    precisionMode: int  # noqa: N815 - ccxt attribute name

    def load_markets(self) -> dict[str, Any]: ...

    def fetch_ohlcv(
        self, symbol: str, timeframe: str, since: int | None = None, limit: int | None = None
    ) -> list[list[Any]]: ...


class CcxtCryptoData:
    def __init__(self, exchange: Exchange, page_limit: int = _PAGE_LIMIT) -> None:
        self._exchange = exchange
        self._page_limit = page_limit
        self.venue = exchange.id
        self._markets: dict[str, Any] | None = None

    @classmethod
    def for_venue(cls, venue: str) -> CcxtCryptoData:
        import ccxt  # noqa: PLC0415 - heavy import, only when a real exchange is needed

        try:
            exchange_cls = getattr(ccxt, venue)
        except AttributeError as exc:
            raise ConfigurationError(f"unknown ccxt venue: {venue!r}") from exc
        return cls(exchange_cls({"enableRateLimit": True}))

    def fetch_bars(
        self, ref: InstrumentRef, timeframe: Timeframe, start: datetime, end: datetime
    ) -> list[Bar]:
        self._check_ref(ref)
        if start.tzinfo is None or end.tzinfo is None:
            raise ValueError("timestamps must be timezone-aware")
        since = _ms(start)
        end_ms = _ms(end)
        step_ms = int(timeframe.step.total_seconds() * 1000)
        bars: list[Bar] = []
        while since < end_ms:
            try:
                rows = self._exchange.fetch_ohlcv(
                    ref.symbol, timeframe.value, since=since, limit=self._page_limit
                )
            except Exception as exc:  # ccxt raises many types; normalize them
                raise ProviderError(f"{self.venue} fetch_ohlcv failed: {exc}") from exc
            page = [_bar(row) for row in rows]
            fresh = [b for b in page if since <= _ms(b.ts) < end_ms]
            bars.extend(fresh)
            if not fresh:
                break
            since = _ms(fresh[-1].ts) + step_ms
        return bars

    def instrument_spec(self, ref: InstrumentRef) -> InstrumentSpec:
        self._check_ref(ref)
        market = self._market(ref.symbol)
        precision = market.get("precision") or {}
        limits = market.get("limits") or {}
        min_cost = (limits.get("cost") or {}).get("min")
        return InstrumentSpec(
            ref,
            quote_currency=str(market["quote"]),
            tick_size=self._step(precision.get("price")),
            lot_step=self._step(precision.get("amount")),
            min_notional=_to_dec(min_cost) if min_cost else None,
        )

    def _market(self, symbol: str) -> dict[str, Any]:
        if self._markets is None:
            try:
                self._markets = self._exchange.load_markets()
            except Exception as exc:
                raise ProviderError(f"{self.venue} load_markets failed: {exc}") from exc
        try:
            market: dict[str, Any] = self._markets[symbol]
        except KeyError as exc:
            raise ProviderError(f"{symbol} is not listed on {self.venue}") from exc
        return market

    def _step(self, value: Any) -> Decimal:
        if value is None:
            raise ProviderError(f"{self.venue} market has no precision")
        mode = self._exchange.precisionMode
        if mode == _TICK_SIZE:
            return _to_dec(value)
        if mode == _DECIMAL_PLACES:
            return Decimal(1).scaleb(-int(value))
        raise ProviderError(f"unsupported ccxt precision mode {mode} on {self.venue}")

    def _check_ref(self, ref: InstrumentRef) -> None:
        if ref.asset_class is not AssetClass.CRYPTO:
            raise ValueError(f"crypto adapter handles crypto only, got {ref}")
        if ref.venue != self.venue:
            raise ValueError(f"{ref} does not belong to venue {self.venue}")


def _ms(ts: datetime) -> int:
    return int(ts.timestamp() * 1000)


def _to_dec(value: Any) -> Decimal:
    return Decimal(str(value))


def _bar(row: list[Any]) -> Bar:
    try:
        ts, o, h, low, c, v = row[:6]
        return Bar(
            ts=datetime.fromtimestamp(ts / 1000, tz=UTC),
            open=_to_dec(o),
            high=_to_dec(h),
            low=_to_dec(low),
            close=_to_dec(c),
            volume=_to_dec(v if v is not None else 0),
        )
    except (TypeError, ValueError, ArithmeticError) as exc:
        raise ProviderError(f"malformed OHLCV row: {row!r}") from exc
