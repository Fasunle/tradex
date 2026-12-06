"""``GET /portfolio/history`` (spec 011): equity vs benchmark, drawdown, goal progress."""

import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy.orm import Session

from tradex_api.testing import T0, Rig
from tradex_core.market import AssetClass, Bar, InstrumentRef, Timeframe
from tradex_db.bar_store import SqlBarStore
from tradex_db.equity_store import SqlEquityStore
from tradex_db.models import CapitalLedgerEntry, LedgerBucket, LedgerEntryType

D = Decimal


def record(rig: Rig, days_ago: float, equity: str) -> None:
    SqlEquityStore(rig.db).record(
        T0 - timedelta(days=days_ago), equity=D(equity), cash=D(0), trading_capital=D(equity)
    )


def deposit(rig: Rig, days_ago: float, amount: str, seq: int) -> None:
    group, at = uuid.uuid4(), T0 - timedelta(days=days_ago)
    entries = [
        (LedgerBucket.EXTERNAL, f"-{amount}"),
        (LedgerBucket.TRADING, amount),
    ]
    with Session(rig.db) as s, s.begin():
        for bucket, value in entries:
            s.add(
                CapitalLedgerEntry(
                    entry_group_id=group,
                    entry_type=LedgerEntryType.DEPOSIT,
                    bucket=bucket,
                    venue="alpaca",
                    amount=D(value),
                    currency="USD",
                    seq=seq,
                    occurred_at=at,
                )
            )


def spy(rig: Rig, closes: list[tuple[float, str]]) -> None:
    store = SqlBarStore(rig.db)
    ref = InstrumentRef("SPY", "alpaca", AssetClass.EQUITY)
    store.ensure_instrument(ref, None)
    bars = [Bar(T0 - timedelta(days=d), D(c), D(c), D(c), D(c), D(1)) for d, c in closes]
    store.upsert_bars(ref, Timeframe.D1, bars)


def history(rig: Rig, rng: str = "all") -> Any:
    r = rig.client.get("/portfolio/history", params={"range": rng})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def account(signed_in: Rig) -> Rig:
    record(signed_in, 40, "10000")
    record(signed_in, 20, "11000")
    deposit(signed_in, 15, "5000", 1)
    record(signed_in, 10, "15400")  # +5,000 deposit, -600 loss
    record(signed_in, 0.5, "16500")
    spy(signed_in, [(41, "400"), (21, "420"), (11, "410"), (1, "440")])
    return signed_in


def test_history_excludes_deposits_and_tracks_drawdown(account: Rig) -> None:
    h = history(account)
    assert h["benchmark_symbol"] == "SPY"
    pts = h["points"]
    assert [p["equity"] for p in pts] == ["10000.00", "11000.00", "15400.00", "16500.00"]
    assert [p["growth"] for p in pts][:3] == ["10000.00", "11000.00", "10400.00"]
    assert D(pts[2]["drawdown"]) == D("0.054545")  # 10,400 vs the 11,000 peak
    assert pts[0]["benchmark"] == "10000.00"
    assert pts[1]["benchmark"] == "10500.00"  # 420 / 400
    s = h["summary"]
    assert D(s["max_drawdown"]) == D("0.054545")
    assert D(s["return_ex_deposits"]) > 0
    assert D(s["return_ex_deposits"]) < D("0.65")  # the raw equity change would be +65%


def test_ranges_filter_and_long_ranges_use_daily_closes(account: Rig) -> None:
    assert len(history(account, "1w")["points"]) == 1
    assert len(history(account, "1m")["points"]) == 3
    SqlEquityStore(account.db).record(
        T0 - timedelta(hours=5), equity=D(16600), cash=D(0), trading_capital=D(0)
    )
    assert len(history(account, "1m")["points"]) == 4  # intraday kept for short ranges
    assert len(history(account, "3m")["points"]) == 4  # same UTC day: one close
    r = account.client.get("/portfolio/history", params={"range": "5y"})
    assert r.status_code == 422


def test_goal_progress_needs_goal_targets(account: Rig) -> None:
    assert history(account)["goal_progress"] is None
    goals = {
        "risk_level": "moderate",
        "max_drawdown": "0.15",
        "starting_capital": "10000",
        "monthly_contribution": "0",
        "target_annual_return": "0.10",
        "horizon_years": "3",
    }
    assert account.client.put("/goals", json=goals, headers=account.csrf()).status_code == 200
    g = history(account)["goal_progress"]
    assert g["on_track"] is True
    assert g["target_value"] == "13310.00"  # 10,000 * 1.1^3
    assert D(g["max_drawdown"]) == D("0.15")
    assert D(g["elapsed_years"]) > D("0.1")


def test_empty_history_and_auth(rig: Rig) -> None:
    assert rig.client.get("/portfolio/history").status_code == 401
    rig.login()
    h = history(rig)
    assert h["points"] == []
    assert h["summary"]["start_equity"] is None
    assert h["goal_progress"] is None
