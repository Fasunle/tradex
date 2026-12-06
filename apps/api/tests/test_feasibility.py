"""Goal feasibility (doc 04 §1, spec 011): Monte Carlo over strategy returns or the benchmark."""

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest

from tradex_api.feasibility import MAX_HORIZON_YEARS, STRATEGY_RETURNS_KEY
from tradex_api.testing import T0, Rig
from tradex_core.market import AssetClass, Bar, InstrumentRef, Timeframe
from tradex_db.bar_store import SqlBarStore

GOAL = {"target_annual_return": "0.10", "horizon_years": "3", "max_drawdown": "0.20"}


def seed_strategy(rig: Rig, n: int = 300) -> None:
    returns = [0.004 if i % 3 else -0.005 for i in range(n)]  # ~+0.1%/day, small dips
    rig.ctx.snapshots.put(
        STRATEGY_RETURNS_KEY,
        {
            "strategy": "trend_rotation",
            "risk_level": "moderate",
            "start": "2024-01-01T00:00:00+00:00",
            "end": "2025-03-01T00:00:00+00:00",
            "periods_per_year": 252,
            "returns": returns,
        },
        rig.clock.now(),
    )


def seed_spy(rig: Rig, n: int = 60) -> None:
    store = SqlBarStore(rig.db)
    ref = InstrumentRef("SPY", "alpaca", AssetClass.EQUITY)
    store.ensure_instrument(ref, None)
    start = T0 - timedelta(days=n + 1)
    bars = []
    for i in range(n):
        close = Decimal(400) + Decimal(i % 7) - Decimal(i % 3)
        bars.append(Bar(start + timedelta(days=i), close, close, close, close, Decimal(1)))
    store.upsert_bars(ref, Timeframe.D1, bars)


def check(rig: Rig, **overrides: str) -> Any:
    return rig.client.post("/goals/feasibility", json={**GOAL, **overrides})


def test_uses_the_walk_forward_returns_and_is_deterministic(signed_in: Rig) -> None:
    seed_strategy(signed_in)
    first = check(signed_in)
    assert first.status_code == 200
    body = first.json()
    assert body == check(signed_in).json()  # fixed seed
    assert body["source"]["kind"] == "strategy_returns"
    assert "trend_rotation" in body["source"]["label"]
    assert body["source"]["start"].startswith("2024-01-01")
    for key in ("probability_of_target", "probability_drawdown_breach"):
        assert 0 <= body[key] <= 1
    assert body["p95_max_drawdown"] >= body["median_max_drawdown"]
    assert body["summary"].startswith("Target 10%/yr")


def test_an_unrealistic_goal_gets_suggestions(signed_in: Rig) -> None:
    seed_strategy(signed_in)
    body = check(signed_in, target_annual_return="1.5", max_drawdown="0.02").json()
    assert body["realistic"] is False
    assert len(body["suggestions"]) == 2


def test_falls_back_to_the_benchmark_and_says_so(signed_in: Rig) -> None:
    seed_spy(signed_in)
    body = check(signed_in).json()
    assert body["source"]["kind"] == "benchmark_proxy"
    assert "SPY" in body["source"]["label"]
    assert "pnpm walkforward" in body["source"]["label"]


def test_too_little_history_is_a_clear_409(signed_in: Rig) -> None:
    r = check(signed_in)
    assert r.status_code == 409
    assert "pnpm walkforward" in r.json()["detail"]
    seed_strategy(signed_in, n=5)  # too short: falls back, and there's no benchmark either
    assert check(signed_in).status_code == 409


@pytest.mark.parametrize(
    "bad",
    [
        {"target_annual_return": "-0.5"},
        {"target_annual_return": "3"},
        {"horizon_years": "0"},
        {"horizon_years": str(MAX_HORIZON_YEARS + 1)},
        {"max_drawdown": "0.9"},
    ],
)
def test_inputs_are_bounded(signed_in: Rig, bad: dict[str, str]) -> None:
    assert check(signed_in, **bad).status_code == 422


def test_needs_a_session_and_is_rate_limited(rig: Rig) -> None:
    assert check(rig).status_code == 401
    rig.login()
    seed_strategy(rig)
    rig.ctx.limiter.per_minute = 3
    codes = [check(rig).status_code for _ in range(4)]
    assert codes[-1] == 429


# ------------------------------------------------------------------ saving goals


FULL = {
    "risk_level": "moderate",
    "max_drawdown": "0.15",
    "goal": "",
    "starting_capital": "10000",
    "monthly_contribution": "500",
    "target_annual_return": "0.10",
    "horizon_years": "3",
}


def put(rig: Rig, body: dict[str, Any]) -> Any:
    return rig.client.put("/goals", json=body, headers=rig.csrf())


def test_goals_store_the_wizard_fields(signed_in: Rig) -> None:
    seed_strategy(signed_in)
    r = put(signed_in, FULL)
    assert r.status_code == 200, r.text
    g = signed_in.client.get("/goals").json()
    assert g["starting_capital"] == "10000"
    assert g["horizon_years"] == "3"
    audit = next(e for e in signed_in.ctx.audit.page() if e.action == "goals_updated")
    assert audit.payload["feasibility"]["source"] == "strategy_returns"
    assert "probability_of_target" in audit.payload["feasibility"]


def test_an_unrealistic_goal_needs_your_acknowledgement(signed_in: Rig) -> None:
    seed_strategy(signed_in)
    wild = {
        **FULL,
        "target_annual_return": "1.5",
        "max_drawdown": "0.05",
        "risk_level": "conservative",
    }
    r = put(signed_in, wild)
    assert r.status_code == 409
    assert "acknowledge" in r.json()["detail"]
    assert put(signed_in, {**wild, "acknowledge_unrealistic": True}).status_code == 200
    audit = next(e for e in signed_in.ctx.audit.page() if e.action == "goals_updated")
    assert audit.payload["feasibility"]["realistic"] is False
    assert audit.payload["acknowledged_unrealistic"] is True


def test_goals_without_a_target_or_without_history_still_save(signed_in: Rig) -> None:
    assert put(signed_in, {"risk_level": "moderate", "max_drawdown": "0.15"}).status_code == 200
    assert signed_in.ctx.snapshots.goals() == {
        "risk_level": "moderate",
        "max_drawdown": "0.15",
        "goal": "",
    }
    assert put(signed_in, FULL).status_code == 200  # no history: saved, feasibility unknown
    audit = next(e for e in signed_in.ctx.audit.page() if e.action == "goals_updated")
    assert audit.payload["feasibility"] is None
    partial = {**FULL, "horizon_years": None}
    assert put(signed_in, partial).status_code == 422  # target and horizon come together


def test_goal_money_fields_are_bounded(signed_in: Rig) -> None:
    for bad in (
        {"starting_capital": "0"},
        {"monthly_contribution": "-1"},
        {"starting_capital": "1.234"},
    ):
        assert put(signed_in, {**FULL, **bad}).status_code == 422
