"""``ResearchData`` for the research agent, backed by stored bars, the quant factors and the
optional news (Alpaca) and filings (SEC EDGAR) adapters. Read-only by construction."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal
from functools import cached_property
from typing import Any, Protocol

from tradex_core.clock import Clock
from tradex_core.market import AssetClass, InstrumentRef
from tradex_data.adapters.alpaca import NewsItem
from tradex_data.adapters.edgar import Filing
from tradex_data.provider import ProviderError
from tradex_quant import indicators as ind
from tradex_quant.factors import FactorScore, composite_scores, raw_factors
from tradex_quant.regime import Regime, RegimeModel
from tradex_quant.series import PriceSeries
from tradex_research.tools import DataUnavailableError, JsonObj

FILINGS_SHOWN = 8
NEWS_SHOWN = 25


class NewsSource(Protocol):
    def fetch_news(self, symbols: list[str], start: datetime, end: datetime) -> list[NewsItem]: ...


class FilingSource(Protocol):
    def recent_filings(
        self, ticker: str, forms: Iterable[str] = ..., since: date | None = None
    ) -> list[Filing]: ...


def _num(value: float, digits: int = 4) -> float | None:
    """Rounded, or None when an indicator lacks history (NaN)."""
    return None if math.isnan(value) else round(value, digits)


class StoreResearchData:
    def __init__(
        self,
        series: Mapping[InstrumentRef, PriceSeries],
        clock: Clock,
        *,
        benchmark: InstrumentRef | None = None,
        news: NewsSource | None = None,
        filings: FilingSource | None = None,
        regime_model: RegimeModel | None = None,
    ) -> None:
        self._series = dict(series)
        self._clock = clock
        self._benchmark = self._series.get(benchmark) if benchmark is not None else None
        self._news = news
        self._filings = filings
        self._regime = regime_model or RegimeModel()

    def _get(self, symbol: str) -> PriceSeries:
        for ref, s in self._series.items():
            if ref.symbol == symbol:
                return s
        raise DataUnavailableError(f"no stored bars for {symbol}")

    @cached_property
    def _raw(self) -> dict[InstrumentRef, dict[str, float]]:
        return {ref: raw_factors(s, self._benchmark) for ref, s in self._series.items()}

    @cached_property
    def _scores(self) -> dict[InstrumentRef, FactorScore]:
        return composite_scores(self._raw)  # ranks are cross-sectional over stored instruments

    def composites(self, *, exclude: InstrumentRef | None = None) -> dict[str, float]:
        """Composite score per symbol (the quant screen), without the benchmark."""
        return {r.symbol: sc.composite for r, sc in self._scores.items() if r != exclude}

    def last_prices(self) -> dict[str, Decimal]:
        return {r.symbol: s.bars[-1].close for r, s in self._series.items()}

    def risk_off(self) -> bool:
        if self._benchmark is None:
            return False
        return self._regime.evaluate(self._benchmark).regime is Regime.RISK_OFF

    def quant_profile(self, symbol: str) -> JsonObj:
        s = self._get(symbol)
        raw = self._raw[s.ref]
        score = self._scores.get(s.ref)
        c = s.close
        year = c[-252:]
        profile: dict[str, Any] = {
            "symbol": symbol,
            "asset_class": s.ref.asset_class.value,
            "last_bar": s.bars[-1].ts.date().isoformat(),
            "last_close": _num(float(c[-1])),
            "universe_size": len(self._series),
            "composite_score": _num(score.composite, 1) if score else None,
            "factor_ranks": {k: round(v, 1) for k, v in score.ranks.items()} if score else {},
            "risk_penalty": _num(score.penalty, 1) if score else None,
            "factors_raw": {k: _num(v) for k, v in raw.items()},
            "levels": {
                "high_52w": _num(float(year.max())),
                "low_52w": _num(float(year.min())),
                "sma_50": _num(float(ind.sma(c, 50)[-1])),
                "sma_200": _num(float(ind.sma(c, 200)[-1])),
                "atr_14": _num(float(ind.atr(s.high, s.low, c, 14)[-1])),
            },
        }
        if self._benchmark is not None:
            state = self._regime.evaluate(self._benchmark)
            profile["regime"] = {"state": state.regime.value, "reasons": list(state.reasons)}
        return profile

    def price_history(self, symbol: str, days: int) -> Sequence[JsonObj]:
        s = self._get(symbol)
        since = s.bars[-1].ts - timedelta(days=days)
        return [
            {
                "date": b.ts.date().isoformat(),
                "open": float(b.open),
                "high": float(b.high),
                "low": float(b.low),
                "close": float(b.close),
                "volume": float(b.volume),
            }
            for b in s.bars
            if b.ts > since
        ]

    def news(self, symbol: str, days: int) -> Sequence[JsonObj]:
        if self._news is None:
            raise DataUnavailableError("news source not configured (Alpaca keys)")
        end = self._clock.now()
        try:
            items = self._news.fetch_news([symbol], end - timedelta(days=days), end)
        except ProviderError as exc:
            raise DataUnavailableError(str(exc)) from exc
        newest = sorted(items, key=lambda n: n.created_at, reverse=True)[:NEWS_SHOWN]
        return [
            {
                "headline": n.headline,
                "summary": n.summary,
                "source": n.source,
                "url": n.url,
                "published": n.created_at.isoformat(),
            }
            for n in newest
        ]

    def filings(self, symbol: str) -> Sequence[JsonObj]:
        if self._get(symbol).ref.asset_class is not AssetClass.EQUITY:
            raise DataUnavailableError(f"{symbol} is not an equity: no SEC filings")
        if self._filings is None:
            raise DataUnavailableError("SEC EDGAR not configured (TRADEX_SEC_USER_AGENT)")
        try:
            found = self._filings.recent_filings(symbol)
        except ProviderError as exc:
            raise DataUnavailableError(str(exc)) from exc
        return [
            {"form": f.form, "filed": f.filed.isoformat(), "url": f.url}
            for f in found[:FILINGS_SHOWN]
        ]

    def earnings_calendar(self, symbol: str) -> JsonObj:
        # No earnings-calendar source yet (doc 05 §3): saying so beats guessing a date.
        self._get(symbol)
        raise DataUnavailableError("no earnings calendar source configured")
