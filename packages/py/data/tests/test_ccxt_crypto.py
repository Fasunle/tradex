from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from tradex_core.market import AssetClass, InstrumentRef, Timeframe
from tradex_data.adapters.ccxt_crypto import CcxtCryptoData
from tradex_data.provider import ConfigurationError, ProviderError

BTC = InstrumentRef("BTC/USD", "kraken", AssetClass.CRYPTO)
T0 = datetime(2026, 1, 1, tzinfo=UTC)
DAY_MS = 86_400_000


def row(day: int, close: float = 100.1) -> list[Any]:
    return [int((T0 + timedelta(days=day)).timestamp() * 1000), 100.0, 101.5, 99.25, close, 12.5]


class FakeExchange:
    id = "kraken"

    def __init__(
        self,
        rows: list[list[Any]] | None = None,
        precision_mode: int = 4,
        markets: dict[str, Any] | None = None,
        fail: Exception | None = None,
    ) -> None:
        self.rows = rows or []
        self.precisionMode = precision_mode
        self.markets = markets or {}
        self.fail = fail
        self.calls: list[tuple[str, str, int | None, int | None]] = []

    def load_markets(self) -> dict[str, Any]:
        if self.fail:
            raise self.fail
        return self.markets

    def fetch_ohlcv(
        self, symbol: str, timeframe: str, since: int | None = None, limit: int | None = None
    ) -> list[list[Any]]:
        self.calls.append((symbol, timeframe, since, limit))
        if self.fail:
            raise self.fail
        assert since is not None
        assert limit is not None
        return [r for r in self.rows if r[0] >= since][:limit]


def test_fetch_bars_paginates_and_converts_floats_exactly() -> None:
    ex = FakeExchange([row(d) for d in range(5)])
    bars = CcxtCryptoData(ex, page_limit=2).fetch_bars(
        BTC, Timeframe.D1, T0, T0 + timedelta(days=4)
    )
    assert [b.ts for b in bars] == [T0 + timedelta(days=d) for d in range(4)]
    assert bars[0].close == Decimal("100.1")  # not 100.099999...
    assert bars[0].low == Decimal("99.25")
    assert [c[2] for c in ex.calls] == [
        int(T0.timestamp() * 1000) + i * 2 * DAY_MS for i in range(2)
    ]
    assert ex.calls[0][1] == "1d"


def test_fetch_bars_stops_on_empty_page_and_handles_null_volume() -> None:
    r = row(0)
    r[5] = None
    ex = FakeExchange([r])
    bars = CcxtCryptoData(ex).fetch_bars(BTC, Timeframe.D1, T0, T0 + timedelta(days=10))
    assert len(bars) == 1
    assert bars[0].volume == 0
    assert len(ex.calls) == 2


def test_fetch_errors_are_normalized() -> None:
    with pytest.raises(ProviderError, match="fetch_ohlcv failed"):
        CcxtCryptoData(FakeExchange(fail=RuntimeError("boom"))).fetch_bars(
            BTC, Timeframe.D1, T0, T0 + timedelta(days=1)
        )
    with pytest.raises(ProviderError, match="malformed"):
        CcxtCryptoData(FakeExchange([[1, "x"]])).fetch_bars(
            BTC, Timeframe.D1, datetime(1970, 1, 1, tzinfo=UTC), T0
        )


def test_rejects_wrong_ref_and_naive_times() -> None:
    adapter = CcxtCryptoData(FakeExchange())
    with pytest.raises(ValueError, match="crypto only"):
        adapter.fetch_bars(InstrumentRef("AAPL", "kraken", AssetClass.EQUITY), Timeframe.D1, T0, T0)
    with pytest.raises(ValueError, match="venue"):
        adapter.fetch_bars(
            InstrumentRef("BTC/USD", "binance", AssetClass.CRYPTO), Timeframe.D1, T0, T0
        )
    with pytest.raises(ValueError, match="timezone"):
        adapter.fetch_bars(BTC, Timeframe.D1, datetime(2026, 1, 1), T0)  # noqa: DTZ001


def market(price: Any, amount: Any, min_cost: Any = 5) -> dict[str, Any]:
    return {
        "BTC/USD": {
            "quote": "USD",
            "precision": {"price": price, "amount": amount},
            "limits": {"cost": {"min": min_cost}},
        }
    }


def test_instrument_spec_tick_size_mode() -> None:
    ex = FakeExchange(markets=market(0.1, 1e-08))
    spec = CcxtCryptoData(ex).instrument_spec(BTC)
    assert spec.tick_size == Decimal("0.1")
    assert spec.lot_step == Decimal("1e-08")
    assert spec.min_notional == Decimal(5)
    assert spec.quote_currency == "USD"


def test_instrument_spec_decimal_places_mode_and_no_min() -> None:
    ex = FakeExchange(precision_mode=2, markets=market(1, 8, None))
    spec = CcxtCryptoData(ex).instrument_spec(BTC)
    assert spec.tick_size == Decimal("0.1")
    assert spec.lot_step == Decimal("0.00000001")
    assert spec.min_notional is None


def test_instrument_spec_errors() -> None:
    with pytest.raises(ProviderError, match="precision mode"):
        CcxtCryptoData(FakeExchange(precision_mode=3, markets=market(1, 1))).instrument_spec(BTC)
    with pytest.raises(ProviderError, match="no precision"):
        CcxtCryptoData(FakeExchange(markets=market(None, 1))).instrument_spec(BTC)
    with pytest.raises(ProviderError, match="not listed"):
        CcxtCryptoData(FakeExchange()).instrument_spec(BTC)
    with pytest.raises(ProviderError, match="load_markets"):
        CcxtCryptoData(FakeExchange(fail=RuntimeError("down"))).instrument_spec(BTC)


def test_markets_loaded_once() -> None:
    ex = FakeExchange(markets=market(0.1, 0.0001))
    calls = 0
    original = ex.load_markets

    def counting() -> dict[str, Any]:
        nonlocal calls
        calls += 1
        return original()

    ex.load_markets = counting  # type: ignore[method-assign]
    adapter = CcxtCryptoData(ex)
    adapter.instrument_spec(BTC)
    adapter.instrument_spec(BTC)
    assert calls == 1


def test_for_venue() -> None:
    assert CcxtCryptoData.for_venue("kraken").venue == "kraken"
    with pytest.raises(ConfigurationError, match="unknown"):
        CcxtCryptoData.for_venue("not_an_exchange")
