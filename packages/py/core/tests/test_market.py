"""Domain types for market data: invalid data can't be represented."""

from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tradex_core.market import AssetClass, Bar, InstrumentRef, InstrumentSpec, Timeframe

T0 = datetime(2026, 1, 5, tzinfo=UTC)
AAPL = InstrumentRef("AAPL", "alpaca", AssetClass.EQUITY)


def bar(**kw: object) -> Bar:
    base: dict[str, object] = {
        "ts": T0,
        "open": Decimal("10"),
        "high": Decimal("12"),
        "low": Decimal("9"),
        "close": Decimal("11"),
        "volume": Decimal("1000"),
    }
    base.update(kw)
    return Bar(**base)  # type: ignore[arg-type]


class TestTimeframe:
    @pytest.mark.parametrize(
        ("tf", "delta"),
        [
            (Timeframe.M15, timedelta(minutes=15)),
            (Timeframe.H1, timedelta(hours=1)),
            (Timeframe.D1, timedelta(days=1)),
        ],
    )
    def test_step(self, tf: Timeframe, delta: timedelta) -> None:
        assert tf.step == delta

    def test_values_are_stable_strings(self) -> None:
        assert [t.value for t in Timeframe] == ["15m", "1h", "1d"]


class TestInstrumentRef:
    def test_normalizes_case(self) -> None:
        ref = InstrumentRef("btc/usd", "Kraken", AssetClass.CRYPTO)
        assert ref.symbol == "BTC/USD"
        assert ref.venue == "kraken"
        assert str(ref) == "kraken:BTC/USD"

    @pytest.mark.parametrize(
        ("symbol", "venue"), [("", "alpaca"), ("AAPL", ""), ("A" * 40, "alpaca")]
    )
    def test_rejects_invalid(self, symbol: str, venue: str) -> None:
        with pytest.raises(ValueError, match=r"symbol|venue"):
            InstrumentRef(symbol, venue, AssetClass.EQUITY)

    def test_hashable_and_equal(self) -> None:
        assert {AAPL, InstrumentRef("aapl", "ALPACA", AssetClass.EQUITY)} == {AAPL}


class TestInstrumentSpec:
    def test_valid(self) -> None:
        spec = InstrumentSpec(AAPL, "USD", Decimal("0.01"), Decimal(1), None)
        assert spec.quote_currency == "USD"

    @pytest.mark.parametrize(
        ("tick", "lot", "min_notional"),
        [
            (Decimal(0), Decimal(1), None),
            (Decimal("0.01"), Decimal(-1), None),
            (Decimal("0.01"), Decimal(1), Decimal(-5)),
        ],
    )
    def test_rejects_non_positive(
        self, tick: Decimal, lot: Decimal, min_notional: Decimal | None
    ) -> None:
        with pytest.raises(ValueError, match="positive"):
            InstrumentSpec(AAPL, "USD", tick, lot, min_notional)

    def test_rejects_float(self) -> None:
        with pytest.raises(TypeError):
            InstrumentSpec(AAPL, "USD", 0.01, Decimal(1), None)  # type: ignore[arg-type]

    def test_rejects_bad_currency(self) -> None:
        with pytest.raises(ValueError, match="currency"):
            InstrumentSpec(AAPL, "u$", Decimal("0.01"), Decimal(1), None)


class TestBar:
    def test_valid_bar(self) -> None:
        b = bar()
        assert b.close == Decimal(11)
        assert b.ts.tzinfo is UTC

    def test_normalizes_timezone_to_utc(self) -> None:
        b = bar(ts=datetime(2026, 1, 5, 1, tzinfo=timezone(timedelta(hours=1))))
        assert b.ts == T0
        assert b.ts.tzinfo is UTC

    def test_accepts_int(self) -> None:
        assert bar(volume=0).volume == 0

    def test_rejects_naive_timestamp(self) -> None:
        with pytest.raises(ValueError, match="timezone"):
            bar(ts=datetime(2026, 1, 5))  # noqa: DTZ001

    @pytest.mark.parametrize("field", ["open", "high", "low", "close", "volume"])
    def test_rejects_float(self, field: str) -> None:
        with pytest.raises(TypeError, match="float"):
            bar(**{field: 1.5})

    def test_rejects_non_finite(self) -> None:
        with pytest.raises(ValueError, match="finite"):
            bar(close=Decimal("NaN"))

    def test_is_immutable(self) -> None:
        with pytest.raises(AttributeError):
            bar().close = Decimal(1)  # type: ignore[misc]

    @given(
        st.decimals(min_value=Decimal("0.0001"), max_value=Decimal("1e6"), places=4),
        st.decimals(min_value=0, max_value=Decimal("1e9"), places=2),
    )
    def test_property_any_finite_decimals_round_trip(self, price: Decimal, volume: Decimal) -> None:
        b = bar(open=price, high=price, low=price, close=price, volume=volume)
        assert (b.open, b.volume) == (price, volume)


def test_instrument_spec_min_qty() -> None:
    ref = InstrumentRef("BTC/USD", "alpaca", AssetClass.CRYPTO)
    assert InstrumentSpec(ref, "USD", Decimal(1), Decimal("1e-9"), None).min_qty is None
    spec = InstrumentSpec(ref, "USD", Decimal(1), Decimal("1e-9"), None, min_qty=Decimal("0.0001"))
    assert spec.min_qty == Decimal("0.0001")
    with pytest.raises(ValueError, match="min_qty"):
        InstrumentSpec(ref, "USD", Decimal(1), Decimal(1), None, min_qty=Decimal(0))
    with pytest.raises(TypeError):
        InstrumentSpec(ref, "USD", Decimal(1), Decimal(1), None, min_qty=0.1)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("quantity", "least", "expected"),
    [
        ("0.000391008", None, "0.000391008"),
        ("0.0003910089", None, "0.000391008"),
        ("0.0000000009", None, "0"),
        ("0", None, "0"),
        ("-0.5", None, "0"),
        ("0.00002", "0.00002", "0.00002"),
        ("0.0000200009", "0.00002", "0.00002"),
        ("0.000019999", "0.00002", "0"),
    ],
)
def test_sellable_rounds_down_and_drops_what_the_venue_refuses(
    quantity: str, least: str | None, expected: str
) -> None:
    ref = InstrumentRef("BTC/USD", "alpaca", AssetClass.CRYPTO)
    smallest = Decimal(least) if least else None
    spec = InstrumentSpec(ref, "USD", Decimal("0.01"), Decimal("0.000000001"), None, smallest)
    assert spec.sellable(Decimal(quantity)) == Decimal(expected)
