from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from tradex_core.clock import FixedClock
from tradex_core.market import AssetClass, Bar, InstrumentRef, InstrumentSpec, Timeframe
from tradex_data.ingest import Ingestor
from tradex_data.provider import ConfigurationError, ProviderError

BTC = InstrumentRef("BTC/USD", "kraken", AssetClass.CRYPTO)
T0 = datetime(2026, 1, 1, tzinfo=UTC)
D = timedelta(days=1)


def bar(day: int, close: str = "100") -> Bar:
    c = Decimal(close)
    return Bar(ts=T0 + day * D, open=c, high=c + 1, low=c - 1, close=c, volume=Decimal(1))


class FakeProvider:
    venue = "kraken"

    def __init__(self, bars: list[Bar]) -> None:
        self.bars = bars
        self.calls: list[tuple[datetime, datetime]] = []
        self.fail = False
        self.rules_known = True

    def fetch_bars(
        self, ref: InstrumentRef, timeframe: Timeframe, start: datetime, end: datetime
    ) -> list[Bar]:
        self.calls.append((start, end))
        if self.fail:
            raise ProviderError("vendor down")
        return [b for b in self.bars if start <= b.ts < end]

    def instrument_spec(self, ref: InstrumentRef) -> InstrumentSpec:
        if not self.rules_known:
            raise ConfigurationError("keys needed for trading rules")
        return InstrumentSpec(ref, "USD", Decimal("0.1"), Decimal("0.0001"), None)


class MemoryStore:
    def __init__(self) -> None:
        self.bars: dict[datetime, Bar] = {}
        self.instruments: list[tuple[InstrumentRef, InstrumentSpec | None]] = []

    def ensure_instrument(self, ref: InstrumentRef, spec: InstrumentSpec | None) -> None:
        self.instruments.append((ref, spec))

    def latest_ts(self, ref: InstrumentRef, timeframe: Timeframe) -> datetime | None:
        return max(self.bars, default=None)

    def read_bars(
        self, ref: InstrumentRef, timeframe: Timeframe, start: datetime, end: datetime
    ) -> list[Bar]:
        return [b for ts, b in sorted(self.bars.items()) if start <= ts < end]

    def upsert_bars(self, ref: InstrumentRef, timeframe: Timeframe, bars: list[Bar]) -> int:
        self.bars.update({b.ts: b for b in bars})
        return len(bars)


def make(bars: list[Bar], now: datetime) -> tuple[Ingestor, FakeProvider, MemoryStore, FixedClock]:
    provider, store, clock = FakeProvider(bars), MemoryStore(), FixedClock(now)
    return Ingestor({"kraken": provider}, store, clock, T0, overlap_bars=2), provider, store, clock


def test_first_run_backfills_only_closed_bars() -> None:
    # now = mid-day 10: bar 10 is still forming and must not be stored.
    ing, provider, store, _ = make([bar(d) for d in range(11)], T0 + 10 * D + timedelta(hours=6))
    report = ing.ingest(BTC, Timeframe.D1)
    assert (report.fetched, report.stored, report.rejected, report.full_refresh) == (
        10,
        10,
        0,
        False,
    )
    assert max(store.bars) == T0 + 9 * D
    assert provider.calls[0][0] == T0
    assert store.instruments[0][0] == BTC
    assert store.instruments[0][1] is not None
    assert report.ok


def test_incremental_run_fetches_from_overlap() -> None:
    ing, provider, store, clock = make([bar(d) for d in range(15)], T0 + 10 * D)
    ing.ingest(BTC, Timeframe.D1)
    clock.advance(3 * D)
    report = ing.ingest(BTC, Timeframe.D1)
    assert provider.calls[1][0] == T0 + 7 * D  # latest (day 9) - 2 bars
    assert report.fetched == 6  # closed days 7..12
    assert not report.full_refresh
    assert max(store.bars) == T0 + 12 * D


def test_changed_overlap_triggers_full_refresh() -> None:
    ing, provider, store, clock = make([bar(d) for d in range(15)], T0 + 10 * D)
    ing.ingest(BTC, Timeframe.D1)
    provider.bars = [bar(d, "50") for d in range(15)]  # 2:1 split re-adjusted everything
    clock.advance(D)
    report = ing.ingest(BTC, Timeframe.D1)
    assert report.full_refresh
    assert report.refresh_reason == "history re-adjusted"
    assert provider.calls[-1][0] == T0
    assert all(b.close == Decimal(50) for b in store.bars.values())
    assert report.stored == 11


def test_qa_rejections_are_not_stored() -> None:
    bad = Bar(
        ts=T0 + D,
        open=Decimal(1),
        high=Decimal("0.5"),
        low=Decimal(1),
        close=Decimal(1),
        volume=Decimal(1),
    )
    ing, _, store, _ = make([bar(0), bad, bar(2)], T0 + 5 * D)
    report = ing.ingest(BTC, Timeframe.D1)
    assert report.rejected == 1
    assert T0 + D not in store.bars
    assert any(i.rule == "ohlc_inconsistent" for i in report.issues)


def test_run_isolates_failures_and_unknown_venues() -> None:
    ing, provider, _, _ = make([bar(0)], T0 + 2 * D)
    provider.fail = True
    eth_binance = InstrumentRef("ETH/USD", "binance", AssetClass.CRYPTO)
    reports = ing.run([BTC, eth_binance], Timeframe.D1)
    assert [r.ok for r in reports] == [False, False]
    assert "vendor down" in (reports[0].error or "")
    assert "binance" in (reports[1].error or "")


def test_constructor_validation() -> None:
    store, clock = MemoryStore(), FixedClock(T0)
    with pytest.raises(ValueError, match="timezone"):
        Ingestor({}, store, clock, datetime(2026, 1, 1))  # noqa: DTZ001
    with pytest.raises(ValueError, match="overlap"):
        Ingestor({}, store, clock, T0, overlap_bars=0)


def test_bars_are_stored_when_trading_rules_are_unavailable() -> None:
    ing, provider, store, _ = make([bar(d) for d in range(3)], T0 + 3 * D)
    provider.rules_known = False
    report = ing.ingest(BTC, Timeframe.D1)
    assert report.ok
    assert report.stored == 3
    assert store.instruments == [(BTC, None)]
    warning = next(i for i in report.issues if i.rule == "no_trading_rules")
    assert "keys needed" in warning.message


def test_full_refresh_on_request_extends_history_backwards() -> None:
    provider, store, clock = (
        FakeProvider([bar(d) for d in range(10)]),
        MemoryStore(),
        FixedClock(T0 + 10 * D),
    )
    late_start = Ingestor({"kraken": provider}, store, clock, T0 + 5 * D)
    late_start.ingest(BTC, Timeframe.D1)
    assert min(store.bars) == T0 + 5 * D
    early = Ingestor({"kraken": provider}, store, clock, T0, full_refresh=True)
    report = early.ingest(BTC, Timeframe.D1)
    assert report.full_refresh
    assert report.refresh_reason == "requested"
    assert min(store.bars) == T0
