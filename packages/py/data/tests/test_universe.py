from pathlib import Path

import pytest

from tradex_core.market import AssetClass, InstrumentRef
from tradex_data.universe import UniverseError, load_universe, parse_universe


def test_default_universe_loads() -> None:
    refs = load_universe()
    assert InstrumentRef("SPY", "alpaca", AssetClass.EQUITY) in refs
    assert InstrumentRef("BTC/USD", "kraken", AssetClass.CRYPTO) in refs
    assert len(refs) == len(set(refs))


def test_load_from_path(tmp_path: Path) -> None:
    f = tmp_path / "u.yaml"
    f.write_text(
        "version: 1\ngroups:\n  - {asset_class: crypto, venue: kraken, symbols: [eth/usd]}\n",
        encoding="utf-8",
    )
    assert load_universe(f) == [InstrumentRef("ETH/USD", "kraken", AssetClass.CRYPTO)]


@pytest.mark.parametrize(
    ("doc", "match"),
    [
        (None, "version"),
        ({"version": 2, "groups": []}, "version"),
        ({"version": 1}, "groups"),
        ({"version": 1, "groups": []}, "groups"),
        ({"version": 1, "groups": [{"venue": "x"}]}, "invalid group"),
        (
            {"version": 1, "groups": [{"asset_class": "bonds", "venue": "x", "symbols": ["A"]}]},
            "invalid",
        ),
        (
            {"version": 1, "groups": [{"asset_class": "equity", "venue": "x", "symbols": []}]},
            "no symbols",
        ),
        (
            {
                "version": 1,
                "groups": [{"asset_class": "equity", "venue": "x", "symbols": ["A", "a"]}],
            },
            "duplicate",
        ),
    ],
)
def test_invalid_universes(doc: object, match: str) -> None:
    with pytest.raises(UniverseError, match=match):
        parse_universe(doc)
