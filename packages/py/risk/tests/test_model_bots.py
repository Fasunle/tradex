from datetime import datetime
from decimal import Decimal

import pytest

from tradex_core.market import AssetClass
from tradex_risk.bots import Bot, BotBook, BotConfigError
from tradex_risk.model import (
    CRYPTO_CLUSTER,
    CheckResult,
    Decision,
    Holding,
    Intent,
    MarketInfo,
    Portfolio,
    Proposal,
    default_cluster,
)
from tradex_risk.testing import NOW, book, bot, crypto, entry, market, portfolio, ref

D = Decimal


def test_default_clusters() -> None:
    assert default_cluster(crypto()) == CRYPTO_CLUSTER
    assert default_cluster(ref("MSFT")) == "single:MSFT"
    assert entry(cluster="tech").cluster_key == "tech"
    assert Holding("b", crypto("ETH/USD"), D(1), D(1)).cluster_key == CRYPTO_CLUSTER


@pytest.mark.parametrize(
    "kwargs",
    [
        {"bot_id": ""},
        {"entry_price": D(0)},
        {"entry_price": D("Infinity")},
        {"strength": D("1.1")},
        {"regime_multiplier": D(-1)},
        {"stop": D(0)},
        {"exit_quantity": D(0)},
    ],
)
def test_proposal_validation(kwargs: dict[str, object]) -> None:
    base: dict[str, object] = {
        "bot_id": "b1",
        "ref": ref(),
        "intent": Intent.ENTRY,
        "entry_price": D(100),
    }
    with pytest.raises(ValueError, match=r"\w"):
        Proposal(**{**base, **kwargs})  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("equity", D(-1)),
        ("cash", D("NaN")),
        ("trading_capital", D(-5)),
        ("peak_equity", D(0)),
        ("day_start_equity", D(-1)),
        ("orders_today", -1),
    ],
)
def test_portfolio_validation(field: str, value: object) -> None:
    base = {
        "equity": D(1),
        "cash": D(1),
        "trading_capital": D(1),
        "peak_equity": D(1),
        "day_start_equity": D(1),
        "week_start_equity": D(1),
    }
    with pytest.raises(ValueError, match=r"\w"):
        Portfolio(**{**base, field: value})  # type: ignore[arg-type]


def test_risk_capital_is_the_smaller_of_equity_and_trading_capital() -> None:
    assert portfolio("120000", capital="100000").risk_capital == D(100000)
    assert portfolio("80000", capital="100000").risk_capital == D(80000)


def test_market_info_validation() -> None:
    with pytest.raises(ValueError, match="last_price"):
        MarketInfo(None, D(0), NOW, NOW)
    with pytest.raises(ValueError, match="timezone"):
        MarketInfo(None, D(1), datetime(2026, 1, 1), NOW)  # noqa: DTZ001
    with pytest.raises(ValueError, match="volatility"):
        MarketInfo(None, D(1), NOW, NOW, annual_volatility=float("nan"))
    assert market(vol=None).annual_volatility is None


def test_decision_reason() -> None:
    ok = Decision(True, D(1), D(9), (CheckResult("a", True, "fine"),))
    assert ok.reason == "approved"
    assert ok.failed == ()
    bad = Decision(False, D(0), None, (CheckResult("a", False, "nope"),))
    assert bad.reason == "a: nope"
    assert Decision(False, D(0), None, ()).reason == "rejected"


# -- bots -----------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "kwargs",
    [
        {"id": ""},
        {"asset_classes": frozenset()},
        {"allocation": D(-1)},
        {"max_positions": 0},
        {"risk_per_trade": D(0)},
    ],
)
def test_bot_validation(kwargs: dict[str, object]) -> None:
    base: dict[str, object] = {
        "id": "b",
        "strategy_id": "s",
        "asset_classes": frozenset({AssetClass.EQUITY}),
        "allocation": D(10),
        "max_positions": 1,
    }
    with pytest.raises(BotConfigError):
        Bot(**{**base, **kwargs})  # type: ignore[arg-type]


def test_allocations_can_never_exceed_trading_capital() -> None:
    b = book(bot("a", allocation="60000"), bot("b", allocation="40000"))
    assert b.allocated == D(100000)
    assert len(b) == 2
    with pytest.raises(BotConfigError, match="exceed"):
        b.upsert(bot("c", allocation="1"))
    b.upsert(bot("a", allocation="50000"))  # replacing a bot counts its new allocation only
    b.upsert(bot("c", allocation="10000"))
    assert {x.id for x in b} == {"a", "b", "c"}
    assert b.get("zzz") is None


def test_pause_and_capital_changes() -> None:
    b = BotBook(D(1000), [bot("a", allocation="800")])
    b.set_paused("a", True)
    assert b.get("a").paused  # type: ignore[union-attr]
    with pytest.raises(BotConfigError, match="unknown"):
        b.set_paused("x", True)
    b.set_trading_capital(D(500))  # lowering is always allowed (doc 09 §2) ...
    assert b.trading_capital == D(500)
    assert not b.consistent_with(D(500))  # ... and the gate then fails closed
    assert b.consistent_with(D(800))
    with pytest.raises(BotConfigError):
        b.set_trading_capital(D(-1))


def test_remove_releases_the_allocation_and_unknown_bots_fail() -> None:
    b = BotBook(D(1000), [bot("a", allocation="600"), bot("b", allocation="400")])
    b.remove("a")
    assert b.get("a") is None
    assert b.allocated == D(400)
    b.upsert(bot("c", allocation="600"))  # the freed allocation can be used again
    with pytest.raises(BotConfigError, match="unknown"):
        b.remove("a")
