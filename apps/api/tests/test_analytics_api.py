"""``/analytics/health`` and ``/backtests`` (spec 012 D2/D3) over seeded marks and snapshots."""

from datetime import timedelta
from decimal import Decimal
from typing import Any, cast

import numpy as np
import pytest
from sqlalchemy.orm import Session

from tradex_api.score_report import days_since_raise
from tradex_api.testing import T0, Rig
from tradex_core.market import AssetClass
from tradex_db.bot_marks_store import BotMark, SqlBotMarkStore
from tradex_db.models import Bot, BotStatus, FillRow, OrderRow
from tradex_db.paper_test import TEST_BOT

D = Decimal
RETURNS = [float(x) for x in np.random.default_rng(3).normal(0.001, 0.01, 300)]


def walkforward(strategy: str) -> dict[str, Any]:
    days = [T0 - timedelta(days=300 - i) for i in range(3)]
    return {
        "strategy": strategy,
        "risk_level": None,
        "sizing": "equal weight, 5",
        "objective": "sharpe",
        "start": days[0].isoformat(),
        "end": days[-1].isoformat(),
        "periods_per_year": 365,
        "returns": RETURNS,
        "in_sample_score": 1.2,
        "out_of_sample_score": None,  # stored as null when it wasn't finite
        "equity": [{"ts": d.isoformat(), "equity": f"{10000 + i}.5"} for i, d in enumerate(days)],
        "metrics": {
            "total_return": 0.123456789,
            "profit_factor": None,
            "trades": 7,
            "odd": True,
        },
        "folds": [
            {
                "index": 1,
                "train_start": days[0].isoformat(),
                "train_end": days[1].isoformat(),
                "test_start": days[1].isoformat(),
                "test_end": days[2].isoformat(),
                "params": {"top_n": 2},
                "train_score": 0.5,
                "test": {"sharpe": 0.7, "trades": 3},
            }
        ],
        "param_stability": {"top_n": [{"value": 2, "count": 1}]},
    }


def add_bot(rig: Rig, name: str, strategy: str, asset: AssetClass) -> None:
    with Session(rig.db) as s, s.begin():
        s.add(
            Bot(
                name=name,
                strategy=strategy,
                asset_class=asset,
                allocation=D(1000),
                allocation_currency="USD",
                status=BotStatus.RUNNING,
                params={},
            )
        )


def mark_days(rig: Rig, name: str, daily: list[float]) -> None:
    store, pnl = SqlBotMarkStore(rig.db), D(0)
    store.record(T0 - timedelta(days=len(daily)), name, allocation=D(1000), unrealized_pnl=pnl)
    for i, r in enumerate(daily):
        pnl += D(str(round(r * 1000, 6)))
        at = T0 - timedelta(days=len(daily) - i - 1)
        store.record(at, name, allocation=D(1000), unrealized_pnl=pnl)


def test_reads_need_a_session(rig: Rig) -> None:
    for path in (
        "/analytics",
        "/analytics/health",
        "/analytics/scores",
        "/backtests",
        "/backtests/trend_rotation",
    ):
        assert rig.client.get(path).status_code == 401


def test_health_with_nothing_yet(signed_in: Rig) -> None:
    body = signed_in.client.get("/analytics/health").json()
    assert body == {
        "as_of": None,
        "bots": [],
        "markets": [],
        "current_drawdown": None,
        "cut_drawdown": None,
        "kill_drawdown": None,
        "daily_pnl": None,
        "daily_loss_limit": None,
    }


def test_health_per_bot_and_market_with_limits(signed_in: Rig) -> None:
    rig = signed_in
    rig.ctx.snapshots.put("walkforward:trend_rotation", walkforward("trend_rotation"), T0)
    rig.ctx.snapshots.put(
        "state",
        {
            "equity": "9500",
            "peak_equity": "10000",
            "day_start_equity": "9600",
            "limits": {"daily_loss": "0.05", "cut_drawdown": "0.1", "kill_drawdown": "0.15"},
        },
        T0,
    )
    add_bot(rig, "good", "trend_rotation", AssetClass.CRYPTO)
    add_bot(rig, "bad", "trend_rotation", AssetClass.CRYPTO)
    add_bot(rig, "new", "pullback_mr", AssetClass.EQUITY)
    mark_days(rig, "good", [0.001] * 30)
    mark_days(rig, "bad", [-0.01] * 30)
    mark_days(rig, "new", [0.001] * 5)
    body = rig.client.get("/analytics/health").json()
    bots = {b["bot_id"]: b for b in body["bots"]}
    assert [b["bot_id"] for b in body["bots"]] == ["bad", "good", "new"]
    good, bad, new = bots["good"], bots["bad"], bots["new"]
    assert good["status"] == "green"
    assert good["days"] == 30
    assert D(good["p2_5"]) <= D(good["p10"]) <= D(good["p50"])
    assert good["backtest_ran_at"] is not None
    assert bad["status"] == "red"
    assert bad["action"] == "Consider pausing."
    assert D(bad["live_return"]) < 0
    assert new["status"] == "unknown"
    assert "needs 20 days" in new["reason"]
    assert new["p10"] is None
    assert new["backtest_ran_at"] is None  # no walk-forward for pullback_mr
    assert body["markets"] == [
        {"asset_class": "crypto", "status": "red", "bots": 2},
        {"asset_class": "equity", "status": "unknown", "bots": 1},
    ]
    assert D(body["current_drawdown"]) == D("0.05")
    assert D(body["daily_pnl"]) == D(-100)
    assert D(body["daily_loss_limit"]) == D(480)
    assert (body["cut_drawdown"], body["kill_drawdown"]) == ("0.1", "0.15")
    assert body["as_of"] is not None


def test_health_of_a_bot_without_marks_is_unknown(signed_in: Rig) -> None:
    add_bot(signed_in, "idle", "trend_rotation", AssetClass.CRYPTO)
    (bot,) = signed_in.client.get("/analytics/health").json()["bots"]
    assert (bot["status"], bot["days"], bot["live_return"], bot["z"]) == ("unknown", 0, None, None)


def test_backtests_list_and_detail(signed_in: Rig) -> None:
    rig = signed_in
    assert rig.client.get("/backtests").json() == []
    rig.ctx.snapshots.put("walkforward:trend_rotation", walkforward("trend_rotation"), T0)
    rig.ctx.snapshots.put("walkforward:pullback_mr", walkforward("pullback_mr"), T0)
    rows = rig.client.get("/backtests").json()
    assert [r["strategy"] for r in rows] == ["pullback_mr", "trend_rotation"]
    assert rows[0]["metrics"] == {
        "total_return": "0.123457",
        "profit_factor": None,
        "trades": "7",
        "odd": None,
    }
    assert rows[0]["folds"] == 1
    body = rig.client.get("/backtests/trend_rotation").json()
    assert body["sizing"] == "equal weight, 5"
    assert (body["in_sample_score"], body["out_of_sample_score"]) == ("1.200000", None)
    assert body["equity"][0]["equity"] == "10000.5"
    assert body["fold_results"][0]["params"] == {"top_n": 2}
    assert body["fold_results"][0]["test"]["sharpe"] == "0.700000"
    assert body["param_stability"] == {"top_n": [{"value": 2, "count": 1}]}


@pytest.mark.parametrize(("path", "code"), [("nope", 404), ("Bad-Name", 422)])
def test_unknown_or_malformed_strategy(signed_in: Rig, path: str, code: int) -> None:
    r = signed_in.client.get(f"/backtests/{path}")
    assert r.status_code == code
    if code == 404:
        assert "pnpm walkforward" in r.json()["detail"]


def trade_pair(
    name: str, n: int, buy: str, sell: str, days_ago: int, *, limit: str = "100"
) -> list[object]:
    """An entry and an exit order with one fill each, ``days_ago`` days before T0."""
    at = T0 - timedelta(days=days_ago)
    rows: list[object] = []
    for side, price, minutes in (("buy", buy, 0), ("sell", sell, 60)):
        coid = f"{name}-{n}-{side}"
        when = at + timedelta(minutes=minutes)
        rows.append(
            OrderRow(
                client_order_id=coid,
                bot_id=name,
                symbol="BTC/USD",
                venue="alpaca",
                asset_class="crypto",
                side=side,
                role="entry" if side == "buy" else "exit",
                order_type="limit",
                quantity=D(1),
                limit_price=D(limit),
                stop_price=None,
                attach_stop=None,
                reservation_id=None,
                status="filled",
                broker_order_id=None,
                filled_quantity=D(1),
                notional_filled=D(0),
                fees=D(0),
                detail="",
                created_at=when,
                updated_at=when,
            )
        )
        rows.append(
            FillRow(
                fill_id=f"f-{coid}",
                client_order_id=coid,
                quantity=D(1),
                price=D(price),
                fee=D(1),
                at=when,
            )
        )
    return rows


def test_analytics_with_nothing_yet(signed_in: Rig) -> None:
    body = signed_in.client.get("/analytics").json()
    assert body["trades"]["trades"] == 0
    assert body["trades"]["win_rate"] is None
    assert body["returns"] == {
        "days": 0,
        "total_return": None,
        "volatility": None,
        "sharpe": None,
        "max_drawdown": None,
    }
    assert body["correlation"] is None
    assert (body["range"], body["bot"], body["market"]) == ("all", None, None)


def test_analytics_metrics_attribution_and_filters(signed_in: Rig) -> None:
    rig = signed_in
    add_bot(rig, "a", "trend_rotation", AssetClass.CRYPTO)
    add_bot(rig, "b", "pullback_mr", AssetClass.EQUITY)
    with Session(rig.db) as s, s.begin():
        # a: +18 (100 -> 120, fees 1 + 1) 10 days ago; -12 (100 -> 90) 100 days ago.
        # b: +8 (100 -> 110) 5 days ago, filled at 100 against a 101 limit.
        s.add_all(trade_pair("a", 1, "100", "120", 10))
        s.add_all(trade_pair("a", 2, "100", "90", 100))
        s.add_all(trade_pair("b", 1, "100", "110", 5, limit="101"))
    mark_days(rig, "a", [0.001 * (i % 3) for i in range(25)])
    mark_days(rig, "b", [0.002 * ((i + 1) % 2) for i in range(25)])
    rig.ctx.snapshots.put(
        "state",
        {
            "positions": [
                {
                    "bot_id": "a",
                    "symbol": "BTC/USD",
                    "venue": "alpaca",
                    "asset_class": "crypto",
                    "quantity": "1",
                    "average_price": "100",
                    "last_price": "150",
                    "unrealized_pnl": "50",
                    "stop": None,
                },
            ]
        },
        T0,
    )
    body = rig.client.get("/analytics").json()
    t = body["trades"]
    assert (t["trades"], t["wins"], t["losses"]) == (3, 2, 1)
    assert D(t["realized_pnl"]) == D(14)  # 18 - 12 + 8
    assert D(t["profit_factor"]) == D("2.166667")  # 26 / 12
    assert t["slippage_fills"] == 6
    assert body["by_bot"] == [
        {"key": "a", "pnl": "6", "trades": 2},
        {"key": "b", "pnl": "8", "trades": 1},
    ]
    assert [r["key"] for r in body["by_strategy"]] == ["pullback_mr", "trend_rotation"]
    assert [r["key"] for r in body["by_market"]] == ["crypto", "equity"]
    assert sum(D(r["pnl"]) for r in body["by_symbol"]) == D(t["realized_pnl"])
    assert body["returns"]["days"] == 25
    assert body["monthly"]
    assert body["rolling_sharpe"] == []  # 25 days: short of the 30-day window
    assert body["correlation"]["bots"] == ["a", "b"]
    assert body["exposure"] == [{"market": "crypto", "value": "150", "share": "1.000000"}]

    recent = rig.client.get("/analytics", params={"range": "1m"}).json()
    assert recent["trades"]["trades"] == 2  # the 100-day-old trade is out
    only_b = rig.client.get("/analytics", params={"bot": "b"}).json()
    assert only_b["by_bot"] == [{"key": "b", "pnl": "8", "trades": 1}]
    assert D(only_b["trades"]["slippage_bps"]) < 0  # bought below the limit: better, not worse
    assert only_b["exposure"] == []
    assert only_b["correlation"] is None
    crypto = rig.client.get("/analytics", params={"market": "crypto"}).json()
    assert [r["key"] for r in crypto["by_bot"]] == ["a"]


@pytest.mark.parametrize("query", [{"range": "5y"}, {"market": "gold"}, {"bot": "bad id!"}])
def test_analytics_rejects_bad_filters(signed_in: Rig, query: dict[str, str]) -> None:
    assert signed_in.client.get("/analytics", params=query).status_code == 422


# ---------------------------------------------------------------- scores (spec 017)

UP = [0.004, -0.001] * 20
DOWN = [-0.004, 0.001] * 20


def add_trades(rig: Rig, name: str, count: int, sell: str) -> None:
    with Session(rig.db) as s, s.begin():
        for n in range(count):
            # Closed before the first mark, so they don't also count as a daily return.
            s.add_all(trade_pair(name, n, "100", sell, 60 + n))


def wf(strategy: str, **metrics: Any) -> dict[str, Any]:
    p = walkforward(strategy)
    p["metrics"] = {"trades": 50, "profit_factor": 1.8, **metrics}
    return p


def scores(rig: Rig) -> dict[str, Any]:
    r = rig.client.get("/analytics/scores")
    assert r.status_code == 200
    return cast("dict[str, Any]", r.json())


def test_scores_with_nothing_yet(signed_in: Rig) -> None:
    assert scores(signed_in) == {"bots": [], "strategies": []}


def test_bots_are_ranked_with_advice_and_funding(signed_in: Rig) -> None:
    rig = signed_in
    rig.ctx.snapshots.put("walkforward:trend_rotation", wf("trend_rotation"), T0)
    for name, daily, trades, sell in (
        ("bad", DOWN, 30, "95"),
        ("good", UP, 30, "110"),
        ("new", UP[:3], 1, "110"),
    ):
        add_bot(rig, name, "trend_rotation", AssetClass.CRYPTO)
        mark_days(rig, name, daily)
        add_trades(rig, name, trades, sell)
    body = scores(rig)
    good, bad, new = body["bots"]
    assert [b["bot_id"] for b in body["bots"]] == ["good", "bad", "new"]
    assert (good["advice"], D(good["suggested_allocation"])) == ("raise", D(1500))
    assert good["score"]["total"] >= 70
    parts = ("risk_return", "drawdown", "trade_quality", "reliability")
    assert float(sum(D(good["score"][k]) for k in parts)) == pytest.approx(
        good["score"]["total"], abs=0.7
    )
    assert (good["days"], good["trades"], D(good["realized_pnl"])) == (40, 30, D(30 * 8))
    assert (bad["advice"], D(bad["suggested_allocation"])) == ("close", D(0))
    assert D(bad["total_return"]) < 0 < D(bad["max_drawdown"])
    assert (new["advice"], new["score"], new["suggested_allocation"]) == ("too_early", None, None)
    assert "17 more days" in new["reason"]


def test_a_bot_without_any_history(signed_in: Rig) -> None:
    add_bot(signed_in, "idle", "pullback_mr", AssetClass.CRYPTO)
    (bot,) = scores(signed_in)["bots"]
    assert (bot["days"], bot["total_return"], bot["max_drawdown"]) == (0, None, None)
    assert bot["advice"] == "too_early"


def test_strategies_count_deleted_bots_and_ignore_test_trades(signed_in: Rig) -> None:
    rig = signed_in
    rig.ctx.snapshots.put("state", {"strategies": ["momentum", "pullback_mr"]}, T0)
    rig.ctx.snapshots.put("walkforward:pullback_mr", wf("pullback_mr"), T0)
    rig.ctx.snapshots.put("walkforward:trend_rotation", wf("trend_rotation"), T0)
    add_bot(rig, "gone", "pullback_mr", AssetClass.CRYPTO)
    mark_days(rig, "gone", DOWN)
    add_trades(rig, "gone", 30, "95")
    add_trades(rig, TEST_BOT, 3, "50")
    with Session(rig.db) as s, s.begin():
        s.query(Bot).filter_by(name="gone").one().status = BotStatus.DELETED
    body = scores(rig)
    assert body["bots"] == []
    rows = {s["strategy"]: s for s in body["strategies"]}
    assert [s["strategy"] for s in body["strategies"]] == [
        "trend_rotation",
        "pullback_mr",
        "momentum",
    ]
    mr = rows["pullback_mr"]
    assert (mr["rating"], mr["bots"], mr["trades"]) == ("poor", 1, 30)
    assert mr["score"] == mr["live"]["total"] < mr["backtest"]["total"]
    assert D(mr["realized_pnl"]) == D(30 * -7)
    assert mr["backtest_ran_at"] is not None
    trend = rows["trend_rotation"]
    assert (trend["live"], trend["score"]) == (None, trend["backtest"]["total"])
    assert (rows["momentum"]["rating"], rows["momentum"]["score"]) == ("unrated", None)


@pytest.mark.parametrize("payload", [{}, {**walkforward("x"), "metrics": None}])
def test_an_unusable_backtest_is_unrated(signed_in: Rig, payload: dict[str, Any]) -> None:
    signed_in.ctx.snapshots.put("walkforward:x", payload, T0)
    (row,) = scores(signed_in)["strategies"]
    assert (row["rating"], row["backtest"]) == ("unrated", None)


def test_days_since_raise_ignores_cuts_and_uses_the_latest_raise() -> None:
    def marks(*allocations: int) -> list[BotMark]:
        return [
            BotMark("b", T0.date() + timedelta(days=i), D(a), D(0), T0)
            for i, a in enumerate(allocations)
        ]

    today = T0.date() + timedelta(days=10)
    assert days_since_raise([], today) is None
    assert days_since_raise(marks(100, 100, 50), today) is None
    assert days_since_raise(marks(100, 200, 100, 150, 150), today) == 7
