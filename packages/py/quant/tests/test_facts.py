"""Market conditions stored with each decision (spec 019)."""

import pytest

from tradex_quant.facts import market_facts
from tradex_quant.testing import close_series


def test_facts_of_a_rising_price() -> None:
    closes = [100.0 + i for i in range(250)]
    f = market_facts(close_series(closes))
    assert f["return_1"] == pytest.approx(349 / 348 - 1, abs=1e-6)
    assert f["return_60"] == pytest.approx(349 / 289 - 1, abs=1e-6)
    assert f["above_sma_20"] == pytest.approx(349 / 339.5 - 1, abs=1e-6)
    assert f["above_sma_200"] == pytest.approx(349 / 249.5 - 1, abs=1e-6)
    assert f["rsi_14"] == 100
    assert f["volume_ratio_20"] == pytest.approx(1)
    assert all(v is not None for v in f.values())


def test_short_history_is_none_not_a_guess() -> None:
    f = market_facts(close_series([100.0, 101.0, 102.0]))
    assert f["return_1"] is not None
    assert (f["return_60"], f["above_sma_200"], f["volatility_20"]) == (None, None, None)


def test_no_bars_no_facts() -> None:
    assert market_facts(close_series([100.0]).head(0)) == {}


def test_later_bars_dont_change_earlier_facts() -> None:
    s = close_series([100.0 + (i * 7) % 13 for i in range(260)])
    longer = close_series([*(100.0 + (i * 7) % 13 for i in range(260)), 5.0, 900.0])
    assert market_facts(longer.head(260)) == market_facts(s)
