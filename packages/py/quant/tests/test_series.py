from datetime import timedelta

import pytest

from tradex_core.market import AssetClass, Timeframe
from tradex_quant.series import PriceSeries, bars_per_year
from tradex_quant.testing import T0
from tradex_quant.testing import close_series as make_series


def test_from_bars_sorts_and_exposes_arrays() -> None:
    s = make_series([1.0, 2.0, 3.0])
    shuffled = PriceSeries.from_bars(s.ref, Timeframe.D1, list(reversed(s.bars)))
    assert list(shuffled.close) == [1.0, 2.0, 3.0]
    assert len(shuffled) == 3
    with pytest.raises(ValueError, match="duplicate"):
        PriceSeries.from_bars(s.ref, Timeframe.D1, [s.bars[0], s.bars[0]])


def test_availability_and_head() -> None:
    s = make_series([1.0, 2.0, 3.0])
    assert s.available_at(0) == T0 + timedelta(days=1)
    assert s.known_count(T0) == 0
    assert s.known_count(T0 + timedelta(days=1)) == 1
    assert s.known_count(T0 + timedelta(days=10)) == 3
    h = s.head(2)
    assert list(h.close) == [1.0, 2.0]
    assert len(h.bars) == 2


def test_bars_per_year() -> None:
    assert bars_per_year(AssetClass.EQUITY, Timeframe.D1) == 252
    assert bars_per_year(AssetClass.CRYPTO, Timeframe.D1) == 365
    assert make_series([1.0]).periods_per_year == 365
