from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import SecretStr
from sqlalchemy.engine import Engine

from tradex_core.clock import FixedClock
from tradex_core.market import AssetClass, Bar, InstrumentRef, Timeframe
from tradex_data.adapters.alpaca import NewsItem
from tradex_data.adapters.edgar import Filing
from tradex_data.config import DataSettings
from tradex_data.provider import ProviderError
from tradex_db.bar_store import SqlBarStore
from tradex_engine.backtest_job import load_series
from tradex_engine.research_data import StoreResearchData
from tradex_engine.research_job import default_sources
from tradex_quant.series import PriceSeries
from tradex_research.tools import DataUnavailableError

NOW = datetime(2025, 5, 20, tzinfo=UTC)
AAPL = InstrumentRef("AAPL", "alpaca", AssetClass.EQUITY)
BTC = InstrumentRef("BTC/USD", "alpaca", AssetClass.CRYPTO)


def _equity(n: int = 30) -> PriceSeries:
    t0 = datetime(2025, 1, 1, tzinfo=UTC)
    bars = [
        Bar(
            t0 + timedelta(days=i),
            Decimal(100 + i),
            Decimal(102 + i),
            Decimal(99 + i),
            Decimal(101 + i),
            Decimal(1000),
        )
        for i in range(n)
    ]
    return PriceSeries.from_bars(AAPL, Timeframe.D1, bars)


class _News:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    def fetch_news(self, symbols: list[str], start: datetime, end: datetime) -> list[NewsItem]:
        if self.fail:
            raise ProviderError("news down")
        old = NewsItem("1", "old", "s", "src", "https://n/1", tuple(symbols), start)
        new = NewsItem("2", "new", "s", "src", "https://n/2", tuple(symbols), end)
        return [old, new]


class _Filings:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    def recent_filings(
        self, ticker: str, forms: Iterable[str] = (), since: date | None = None
    ) -> list[Filing]:
        if self.fail:
            raise ProviderError("unknown ticker for SEC")
        return [Filing("0000320193", "10-Q", "0000320193-25-000001", date(2025, 5, 1), "q.htm")]


def _data(engine: Engine, **kwargs: object) -> StoreResearchData:
    store = SqlBarStore(engine)
    series = load_series(store, store.list_instruments(), Timeframe.D1)
    series[AAPL] = _equity()
    return StoreResearchData(series, FixedClock(NOW), **kwargs)  # type: ignore[arg-type]


def test_quant_profile_has_scores_levels_and_regime(engine: Engine) -> None:
    data = _data(engine, benchmark=BTC)
    profile = data.quant_profile("ETH/USD")
    assert profile["universe_size"] == 4
    assert profile["composite_score"] is not None
    assert set(profile["levels"]) == {"high_52w", "low_52w", "sma_50", "sma_200", "atr_14"}
    assert profile["regime"]["state"] in {"risk_on", "risk_off"}
    short = data.quant_profile("AAPL")  # 30 bars: long indicators are unknown, not invented
    assert short["levels"]["sma_200"] is None
    assert "regime" not in _data(engine).quant_profile("BTC/USD")


def test_price_history_window(engine: Engine) -> None:
    rows = _data(engine).price_history("AAPL", 5)
    assert len(rows) == 5
    assert rows[-1]["date"] == "2025-01-30"


def test_news_newest_first_and_failures_become_unavailable(engine: Engine) -> None:
    assert [n["headline"] for n in _data(engine, news=_News()).news("AAPL", 3)] == ["new", "old"]
    with pytest.raises(DataUnavailableError, match="not configured"):
        _data(engine).news("AAPL", 3)
    with pytest.raises(DataUnavailableError, match="news down"):
        _data(engine, news=_News(fail=True)).news("AAPL", 3)


def test_filings_only_for_equities(engine: Engine) -> None:
    rows = _data(engine, filings=_Filings()).filings("AAPL")
    assert rows[0]["form"] == "10-Q"
    assert rows[0]["url"].startswith("https://www.sec.gov/")
    with pytest.raises(DataUnavailableError, match="not an equity"):
        _data(engine, filings=_Filings()).filings("BTC/USD")
    with pytest.raises(DataUnavailableError, match="not configured"):
        _data(engine).filings("AAPL")
    with pytest.raises(DataUnavailableError, match="unknown ticker"):
        _data(engine, filings=_Filings(fail=True)).filings("AAPL")


def test_unknown_symbol_and_missing_earnings_calendar(engine: Engine) -> None:
    data = _data(engine)
    with pytest.raises(DataUnavailableError, match="no stored bars"):
        data.quant_profile("NOPE")
    with pytest.raises(DataUnavailableError, match="earnings calendar"):
        data.earnings_calendar("AAPL")


def test_default_sources_follow_the_configured_keys() -> None:
    empty = default_sources(DataSettings(_env_file=None))
    assert empty.news is None
    assert empty.filings is None
    full = default_sources(
        DataSettings(
            _env_file=None,
            alpaca_api_key_id=SecretStr("id"),
            alpaca_api_secret_key=SecretStr("secret"),
            sec_user_agent=SecretStr("Tradex research test@example.com"),
        )
    )
    assert full.news is not None
    assert full.filings is not None
