from datetime import UTC, datetime, timedelta
from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from tradex_core.market import AssetClass, Bar, Timeframe
from tradex_data.qa import QAConfig, Severity, validate_bars

MON = datetime(2026, 1, 5, 5, tzinfo=UTC)  # a Monday


def bar(ts: datetime, close: str = "100", **kw: str) -> Bar:
    c = Decimal(close)
    values = {"open": c, "high": c + 1, "low": c - 1, "close": c, "volume": Decimal(10)}
    values |= {k: Decimal(v) for k, v in kw.items()}
    return Bar(ts=ts, **values)


def rules(report_issues: list) -> list[str]:  # type: ignore[type-arg]
    return [i.rule for i in report_issues]


def test_clean_series_has_no_issues_and_is_sorted() -> None:
    bars = [bar(MON + timedelta(days=d)) for d in (2, 0, 1)]
    report = validate_bars(bars, AssetClass.EQUITY, Timeframe.D1)
    assert report.issues == []
    assert [b.ts for b in report.accepted] == [MON + timedelta(days=d) for d in range(3)]


def test_errors_block_bars() -> None:
    bars = [
        bar(MON),
        bar(MON, close="101"),  # duplicate
        bar(MON + timedelta(days=1), low="0", open="1", close="1", high="2"),  # non-positive
        bar(MON + timedelta(days=2), volume="-1"),
        bar(MON + timedelta(days=3), high="99.5"),  # high below close
        bar(MON + timedelta(days=4), low="100.5"),  # low above close
    ]
    report = validate_bars(bars, AssetClass.EQUITY, Timeframe.D1)
    assert len(report.accepted) == 1
    assert rules(report.errors) == [
        "duplicate",
        "non_positive_price",
        "negative_volume",
        "ohlc_inconsistent",
        "ohlc_inconsistent",
    ]
    assert all(i.severity is Severity.ERROR for i in report.errors)


def test_outlier_is_a_warning_and_bar_is_kept() -> None:
    report = validate_bars(
        [bar(MON), bar(MON + timedelta(days=1), close="150")], AssetClass.EQUITY, Timeframe.D1
    )
    assert len(report.accepted) == 2
    assert rules(report.warnings) == ["outlier_move"]


def test_equity_daily_gaps_skip_weekends_and_allow_holidays() -> None:
    fri = MON + timedelta(days=4)
    next_mon = MON + timedelta(days=7)
    assert validate_bars([bar(fri), bar(next_mon)], AssetClass.EQUITY, Timeframe.D1).issues == []
    holiday = [bar(MON), bar(MON + timedelta(days=2))]  # Tuesday missing
    assert validate_bars(holiday, AssetClass.EQUITY, Timeframe.D1).issues == []
    week_missing = [bar(MON), bar(next_mon)]
    report = validate_bars(week_missing, AssetClass.EQUITY, Timeframe.D1)
    assert rules(report.warnings) == ["gap"]
    assert "4 bar(s)" in report.warnings[0].message


def test_crypto_is_continuous() -> None:
    bars = [bar(MON), bar(MON + timedelta(days=2))]
    assert rules(validate_bars(bars, AssetClass.CRYPTO, Timeframe.D1).warnings) == ["gap"]


def test_equity_intraday_gaps_only_within_a_day() -> None:
    h = Timeframe.H1
    overnight = [bar(MON.replace(hour=20)), bar(MON.replace(hour=14) + timedelta(days=1))]
    assert validate_bars(overnight, AssetClass.EQUITY, h).issues == []
    same_day = [bar(MON.replace(hour=14)), bar(MON.replace(hour=17))]
    assert rules(validate_bars(same_day, AssetClass.EQUITY, h).warnings) == ["gap"]


def test_staleness() -> None:
    bars = [bar(MON)]
    fresh = MON + timedelta(days=4)
    stale = MON + timedelta(days=6)
    assert validate_bars(bars, AssetClass.EQUITY, Timeframe.D1, now=fresh).issues == []
    report = validate_bars(bars, AssetClass.EQUITY, Timeframe.D1, now=stale)
    assert rules(report.warnings) == ["stale"]
    crypto = validate_bars(bars, AssetClass.CRYPTO, Timeframe.D1, now=fresh)
    assert rules(crypto.warnings) == ["stale"]
    assert validate_bars([], AssetClass.CRYPTO, Timeframe.D1, now=fresh).issues == []


def test_custom_config() -> None:
    cfg = QAConfig(max_missing_equity_days=0)
    holiday = [bar(MON), bar(MON + timedelta(days=2))]
    assert rules(validate_bars(holiday, AssetClass.EQUITY, Timeframe.D1, config=cfg).warnings) == [
        "gap"
    ]


# One list draw per example (not ~200 separate draws) keeps generation fast under load.
_STEPS = st.lists(
    st.tuples(
        st.integers(-20, 20),  # close move, percent
        st.integers(0, 100),  # high above max(open, close), cents
        st.integers(0, 100),  # low below min(open, close), cents
        st.integers(0, 10**6),  # volume
    ),
    min_size=1,
    max_size=40,
)


@st.composite
def valid_series(draw: st.DrawFn) -> list[Bar]:
    price = Decimal(draw(st.integers(min_value=100, max_value=100_000))) / 100
    bars = []
    for i, (move, up, down, vol) in enumerate(draw(_STEPS)):
        close = max(price * (1 + Decimal(move) / 100), Decimal("0.01")).quantize(Decimal("0.01"))
        hi = max(price, close) + Decimal(up) / 100
        lo = max(min(price, close) - Decimal(down) / 100, Decimal("0.01"))
        lo = min(lo, price, close)
        ts = MON + timedelta(hours=i)
        bars.append(Bar(ts=ts, open=price, high=hi, low=lo, close=close, volume=Decimal(vol)))
        price = close
    return bars


@given(valid_series())
def test_property_valid_series_produce_no_errors(bars: list[Bar]) -> None:
    report = validate_bars(bars, AssetClass.CRYPTO, Timeframe.H1)
    assert report.errors == []
    assert report.accepted == bars
