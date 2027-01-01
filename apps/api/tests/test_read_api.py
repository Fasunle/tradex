"""Read endpoints (spec 010) over seeded orders, fills, ledger, proposals, reports and the
engine's snapshots."""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from tradex_api.queries import bot_analytics
from tradex_api.schemas import FillOut
from tradex_api.testing import T0, Rig
from tradex_core.market import AssetClass
from tradex_db.commands import CommandStatus
from tradex_db.models import (
    Bot,
    BotStatus,
    CapitalLedgerEntry,
    ExternalTransferRow,
    FillRow,
    LedgerBucket,
    LedgerEntryType,
    OrderRow,
    ProposalRow,
    ResearchReportRow,
)
from tradex_db.paper_test import SNAPSHOT_KEY, TEST_BOT

D = Decimal
BOT = "crypto-mr"
STATE = {
    "mode": "paper",
    "cash": "9000",
    "equity": "10100",
    "trading_capital": "10000",
    "peak_equity": "10200",
    "day_start_equity": "10000",
    "positions": [
        {
            "bot_id": BOT,
            "symbol": "BTC/USD",
            "venue": "alpaca",
            "asset_class": "crypto",
            "quantity": "0.02",
            "average_price": "50000",
            "last_price": "55000",
            "unrealized_pnl": "100",
            "stop": "48000",
        }
    ],
    "breakers": {
        "killed": False,
        "halted": False,
        "reconciliation_halted": False,
        "entries_enabled": True,
    },
    "bots": [{"id": BOT, "crashed": None}, {"id": "eq-trend", "crashed": "boom"}],
    "pending_approvals": 1,
}


def _order(coid: str, side: str, qty: str, at_min: int, bot: str = BOT) -> OrderRow:
    at = T0 + timedelta(minutes=at_min)
    return OrderRow(
        client_order_id=coid,
        bot_id=bot,
        symbol="BTC/USD",
        venue="alpaca",
        asset_class="crypto",
        side=side,
        role="entry" if side == "buy" else "exit",
        order_type="limit",
        quantity=D(qty),
        limit_price=D(100),
        stop_price=None,
        attach_stop=None,
        reservation_id=None,
        status="filled",
        broker_order_id=None,
        filled_quantity=D(qty),
        notional_filled=D(0),
        fees=D(0),
        detail="",
        created_at=at,
        updated_at=at,
    )


def _fill(fid: str, coid: str, qty: str, price: str, at_min: int) -> FillRow:
    return FillRow(
        fill_id=fid,
        client_order_id=coid,
        quantity=D(qty),
        price=D(price),
        fee=D(1),
        at=T0 + timedelta(minutes=at_min),
    )


def _ledger(
    group: uuid.UUID, kind: LedgerEntryType, bucket: LedgerBucket, amount: str, seq: int
) -> CapitalLedgerEntry:
    return CapitalLedgerEntry(
        entry_group_id=group,
        entry_type=kind,
        bucket=bucket,
        venue="alpaca",
        amount=D(amount),
        currency="USD",
        reference="memo",
        approved_by=None,
        seq=seq,
        occurred_at=T0,
    )


REPORT_ID = uuid.uuid4()


def seed(rig: Rig) -> None:
    rig.ctx.snapshots.put("state", STATE, rig.clock.now())
    deposit, approve, pnl = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with Session(rig.db) as s, s.begin():
        s.add_all(
            [
                Bot(
                    name=BOT,
                    strategy="crypto_mr",
                    asset_class=AssetClass.CRYPTO,
                    allocation=D(10_000),
                    allocation_currency="USD",
                    autonomy_level=2,
                    status=BotStatus.RUNNING,
                    params={"lookback": 20},
                ),
                Bot(
                    name="eq-trend",
                    strategy="pullback_mr",
                    asset_class=AssetClass.EQUITY,
                    allocation=D(0),
                    allocation_currency="USD",
                    status=BotStatus.PAUSED,
                    params={},
                ),
                _order("b1", "buy", "1", 0),
                _order("b2", "buy", "1", 1),
                _order("s1", "sell", "1", 2),
                _order("s2", "sell", "1", 3),
                _fill("f1", "b1", "1", "100", 0),
                _fill("f2", "b2", "1", "120", 1),
                _fill("f3", "s1", "1", "150", 2),
                _fill("f4", "s2", "1", "100", 3),
                _ledger(deposit, LedgerEntryType.DEPOSIT, LedgerBucket.EXTERNAL, "-10000", 1),
                _ledger(deposit, LedgerEntryType.DEPOSIT, LedgerBucket.VAULT, "10000", 1),
                _ledger(
                    approve, LedgerEntryType.APPROVE_TO_TRADING, LedgerBucket.VAULT, "-10000", 2
                ),
                _ledger(
                    approve, LedgerEntryType.APPROVE_TO_TRADING, LedgerBucket.TRADING, "10000", 2
                ),
                _ledger(pnl, LedgerEntryType.REALIZED_PNL, LedgerBucket.MARKET, "-50", 3),
                _ledger(pnl, LedgerEntryType.REALIZED_PNL, LedgerBucket.TRADING, "50", 3),
                ExternalTransferRow(
                    venue="alpaca", amount=D(10_000), currency="USD", detected_at=T0, note="seed"
                ),
                ResearchReportRow(
                    id=REPORT_ID,
                    symbol="BTC/USD",
                    as_of=T0 - timedelta(days=1),
                    model="claude-opus-5-5",
                    verdict="bullish",
                    conviction=3,
                    horizon_days=20,
                    entry_price=D(50_000),
                    cost_usd=D("0.4"),
                    unverified_sources=0,
                    payload={"thesis": "t" * 400, "sources": [{"url": "https://x"}]},
                ),
                ProposalRow(
                    id="p-old",
                    bot_id=BOT,
                    symbol="ETH/USD",
                    venue="alpaca",
                    asset_class="crypto",
                    quantity=D(1),
                    entry_price=D(3000),
                    stop=None,
                    reason="signal",
                    status="approved",
                    decided_by="me",
                    detail="sent",
                    created_at=T0 + timedelta(minutes=5),
                    expires_at=T0 + timedelta(hours=1),
                ),
                ProposalRow(
                    id="p-new",
                    bot_id=BOT,
                    symbol="BTC/USD",
                    venue="alpaca",
                    asset_class="crypto",
                    quantity=D("0.01"),
                    entry_price=D(55_000),
                    stop=D(52_000),
                    reason="pullback",
                    status="pending",
                    decided_by=None,
                    detail="approved by risk: size 0.01",
                    created_at=T0,
                    expires_at=T0 + timedelta(hours=1),
                ),
            ]
        )


@pytest.fixture
def seeded(signed_in: Rig) -> Rig:
    seed(signed_in)
    return signed_in


@pytest.mark.parametrize(
    "path",
    [
        "/portfolio",
        "/positions",
        "/orders",
        "/fills",
        "/bots",
        f"/bots/{BOT}",
        "/proposals",
        "/research/reports",
        "/research/scorecard",
        "/capital",
        "/capital/ledger",
        "/capital/transfers",
        "/capital/export.csv?kind=ledger",
        "/analytics/bots",
        "/audit",
        "/audit/verify",
        "/goals",
        "/commands",
    ],
)
def test_every_read_needs_a_session(rig: Rig, path: str) -> None:
    assert rig.client.get(path).status_code == 401


def test_portfolio_comes_from_the_engine_snapshot(seeded: Rig) -> None:
    p = seeded.client.get("/portfolio").json()
    assert p["equity"] == "10100"
    assert p["pnl_today"] == "100"
    assert D(p["exposure"]) == D("1100")  # 0.02 * 55,000
    assert D(p["pnl_total"]) == D(150)  # realized 50 (ledger) + unrealized 100
    assert p["stale"] is False
    assert p["breakers"]["entries_enabled"] is True
    assert p["pending_approvals"] == 1
    assert p["simulated_transfers"] is False  # not published (older engine): forms stay hidden
    seeded.clock.advance(timedelta(minutes=4))
    seeded.client.get("/auth/me")
    assert seeded.client.get("/portfolio").json()["stale"] is True


def test_portfolio_says_when_the_engine_can_simulate_transfers(seeded: Rig) -> None:
    seeded.ctx.snapshots.put("state", {**STATE, "simulated_transfers": True}, seeded.clock.now())
    assert seeded.client.get("/portfolio").json()["simulated_transfers"] is True


def test_portfolio_is_503_until_the_engine_publishes(signed_in: Rig) -> None:
    assert signed_in.client.get("/portfolio").status_code == 503
    assert signed_in.client.get("/positions").status_code == 503


def test_positions_filter_by_bot(seeded: Rig) -> None:
    assert len(seeded.client.get("/positions").json()) == 1
    assert seeded.client.get("/positions", params={"bot_id": "other"}).json() == []


def test_orders_and_fills(seeded: Rig) -> None:
    orders = seeded.client.get("/orders").json()
    assert [o["client_order_id"] for o in orders] == ["s2", "s1", "b2", "b1"]
    assert seeded.client.get("/orders", params={"status": "open"}).json() == []
    assert len(seeded.client.get("/orders", params={"bot_id": BOT, "limit": 2}).json()) == 2
    assert seeded.client.get("/orders", params={"limit": 0}).status_code == 422
    fills = seeded.client.get("/fills", params={"bot_id": BOT}).json()
    assert [f["fill_id"] for f in fills] == ["f4", "f3", "f2", "f1"]
    assert fills[0]["side"] == "sell"


def test_bots_list_and_detail(seeded: Rig) -> None:
    bots = {b["id"]: b for b in seeded.client.get("/bots").json()}
    assert bots[BOT]["autonomy"] == 2
    assert bots[BOT]["open_positions"] == 1
    assert bots["eq-trend"]["crashed"] == "boom"
    assert bots["eq-trend"]["status"] == "paused"
    seeded.client.post(f"/bots/{BOT}/pause", headers=seeded.command_headers("detail-key-1"))
    detail = seeded.client.get(f"/bots/{BOT}").json()
    assert detail["params"] == {"lookback": 20}
    assert len(detail["positions"]) == 1
    assert len(detail["recent_orders"]) == 4
    assert [c["kind"] for c in detail["recent_commands"]] == ["pause_bot"]
    assert seeded.client.get("/bots/nope").status_code == 404


def test_deleted_bots_are_hidden_but_their_history_keeps_the_name(seeded: Rig) -> None:
    """Spec 013: an archived bot leaves the lists and 404s; its orders still show its name."""
    with Session(seeded.db) as s, s.begin():
        row = s.query(Bot).filter_by(name=BOT).one()
        row.status = BotStatus.DELETED
    assert [b["id"] for b in seeded.client.get("/bots").json()] == ["eq-trend"]
    assert seeded.client.get(f"/bots/{BOT}").status_code == 404
    assert {o["bot_id"] for o in seeded.client.get("/orders").json()} == {BOT}
    health = seeded.client.get("/analytics/health").json()
    assert BOT not in [b["bot_id"] for b in health["bots"]]


def test_bots_carry_their_money_summary(seeded: Rig) -> None:
    bots = {b["id"]: b for b in seeded.client.get("/bots").json()}
    assert D(bots[BOT]["allocation_used"]) == D(1000)  # 0.02 BTC at a 50,000 average cost
    assert D(bots[BOT]["unrealized_pnl"]) == D(100)
    # Average cost 111 (two buys + 1 fee each): 150 - 111 - 1 = 38, then 100 - 111 - 1 = -12.
    assert D(bots[BOT]["realized_pnl"]) == D(26)
    assert D(bots["eq-trend"]["allocation_used"]) == 0
    assert D(bots["eq-trend"]["realized_pnl"]) == 0
    assert bots["eq-trend"]["unrealized_pnl"] is None  # nothing held, nothing to mark


def test_bots_carry_their_loss_limits(seeded: Rig) -> None:
    bots = {b["id"]: b for b in seeded.client.get("/bots").json()}
    limits = {k: D(v) for k, v in bots[BOT]["limits"].items()}
    assert limits == {
        "stop_loss": D("0.01"),
        "risk_per_trade": D("0.005"),
        "daily_loss": D("0.02"),
        "max_loss": D("0.10"),
    }
    assert bots[BOT]["losses"] is None  # the engine hasn't published any yet


def test_positions_show_stop_distance_time_in_trade_and_thesis(seeded: Rig) -> None:
    with Session(seeded.db) as s, s.begin():
        s.add_all([_order("b3", "buy", "0.02", 10), _fill("f5", "b3", "0.02", "50000", 10)])
    for held in (
        seeded.client.get("/positions").json()[0],
        seeded.client.get(f"/bots/{BOT}").json()["positions"][0],
        seeded.client.get("/portfolio").json()["positions"][0],
    ):
        assert held["stop_distance"] == "0.127273"  # (55,000 - 48,000) / 55,000
        assert held["opened_at"].startswith((T0 + timedelta(minutes=10)).isoformat()[:19])
        assert held["report_id"] == str(REPORT_ID)


def test_a_position_without_a_stop_price_or_fills(signed_in: Rig) -> None:
    seed(signed_in)
    bare = {
        "bot_id": BOT,
        "symbol": "SOL/USD",
        "venue": "alpaca",
        "asset_class": "crypto",
        "quantity": "1",
        "average_price": "100",
        "last_price": None,
        "unrealized_pnl": None,
        "stop": None,
    }
    signed_in.ctx.snapshots.put("state", {**STATE, "positions": [bare]}, T0)
    held = signed_in.client.get("/positions").json()[0]
    assert held["stop_distance"] is None
    assert held["opened_at"] is None  # no fills for it: opened before our records
    assert held["report_id"] is None


def test_proposals_filter_by_bot(seeded: Rig) -> None:
    assert len(seeded.client.get("/proposals", params={"bot_id": BOT}).json()) == 2
    assert seeded.client.get("/proposals", params={"bot_id": "eq-trend"}).json() == []


def test_strategies_come_from_the_engine(signed_in: Rig) -> None:
    assert signed_in.client.get("/bots/strategies").json() == []  # engine not started yet
    signed_in.ctx.snapshots.put("state", {**STATE, "strategies": ["pullback_mr", "trend"]}, T0)
    assert signed_in.client.get("/bots/strategies").json() == ["pullback_mr", "trend"]


def test_bots_without_an_engine_snapshot(signed_in: Rig) -> None:
    seed(signed_in)
    signed_in.ctx.snapshots.put("state", {**STATE, "bots": [], "positions": []}, T0)
    assert all(b["crashed"] is None for b in signed_in.client.get("/bots").json())


def test_proposals_pending_first_with_research(seeded: Rig) -> None:
    props = seeded.client.get("/proposals").json()
    assert [p["id"] for p in props] == ["p-new", "p-old"]
    assert props[0]["research"]["verdict"] == "bullish"
    assert len(props[0]["research"]["thesis"]) == 300
    assert props[1]["research"] is None  # no ETH report
    assert [p["id"] for p in seeded.client.get("/proposals?status=approved").json()] == ["p-old"]
    assert seeded.client.get("/proposals?status=DROP TABLE").status_code == 422


def test_research_reports_and_scorecard(seeded: Rig) -> None:
    reports = seeded.client.get("/research/reports").json()
    assert reports[0]["id"] == str(REPORT_ID)
    assert seeded.client.get("/research/reports", params={"symbol": "ETH/USD"}).json() == []
    full = seeded.client.get(f"/research/reports/{REPORT_ID}").json()
    assert full["report"]["sources"] == [{"url": "https://x"}]
    assert seeded.client.get(f"/research/reports/{uuid.uuid4()}").status_code == 404
    assert seeded.client.get("/research/reports/not-a-uuid").status_code == 422
    empty = seeded.client.get("/research/scorecard").json()
    assert empty == {"as_of": None, "reports": 0, "benchmark": None, "horizons": [], "rows": []}
    seeded.ctx.snapshots.put(
        "scorecard",
        {"reports": 3, "benchmark": "SPY", "horizons": [5], "rows": [{"verdict": "bullish"}]},
        T0,
    )
    card = seeded.client.get("/research/scorecard").json()
    assert card["reports"] == 3
    assert card["benchmark"] == "SPY"
    assert card["rows"] == [{"verdict": "bullish"}]


def test_capital_balances_ledger_and_transfers(seeded: Rig) -> None:
    (account,) = seeded.client.get("/capital").json()["accounts"]
    assert D(account["trading_capital"]) == D(10_050)
    assert D(account["vault"]) == D(0)
    assert D(account["net_deposits"]) == D(10_000)
    assert D(account["realized_pnl"]) == D(50)
    assert D(account["paid_out"]) == D(0)
    ledger = seeded.client.get("/capital/ledger").json()
    assert len(ledger) == 6
    older = seeded.client.get("/capital/ledger", params={"before": ledger[1]["id"]}).json()
    assert len(older) == 4
    assert seeded.client.get("/capital/transfers").json()[0]["note"] == "seed"


def test_capital_totals_across_venues(seeded: Rig) -> None:
    group = uuid.uuid4()
    legs = [
        _ledger(group, LedgerEntryType.DEPOSIT, LedgerBucket.EXTERNAL, "-500", 4),
        _ledger(group, LedgerEntryType.DEPOSIT, LedgerBucket.VAULT, "500", 4),
    ]
    for leg in legs:
        leg.venue = "kraken"  # a second venue
    with Session(seeded.db) as s, s.begin():
        s.add_all(legs)
    body = seeded.client.get("/capital").json()
    assert [a["venue"] for a in body["accounts"]] == ["alpaca", "kraken"]
    (total,) = body["totals"]
    assert (total["venue"], total["currency"]) == ("all", "USD")
    assert D(total["net_deposits"]) == D(10_500)
    assert D(total["vault"]) == D(500)
    assert D(total["trading_capital"]) == D(10_050)


def test_ledger_filters_for_sweep_history(seeded: Rig) -> None:
    rows = seeded.client.get(
        "/capital/ledger", params={"entry_type": "realized_pnl", "bucket": "trading"}
    ).json()
    assert [(r["entry_type"], r["bucket"], D(r["amount"])) for r in rows] == [
        ("realized_pnl", "trading", D(50))
    ]
    assert seeded.client.get("/capital/ledger", params={"entry_type": "sweep"}).json() == []
    assert seeded.client.get("/capital/ledger", params={"entry_type": "x;"}).status_code == 422
    assert seeded.client.get("/capital/ledger", params={"bucket": "nope"}).status_code == 422


def test_csv_exports(seeded: Rig) -> None:
    with Session(seeded.db) as s, s.begin():
        s.add(
            ExternalTransferRow(
                venue="alpaca",
                amount=D("-25.5"),
                currency="USD",
                detected_at=T0 + timedelta(days=1),
                note='=HYPERLINK("http://evil")',
            )
        )
    r = seeded.client.get("/capital/export.csv", params={"kind": "transfers"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert 'attachment; filename="tradex-transfers-' in r.headers["content-disposition"]
    lines = r.text.splitlines()
    assert lines[0] == "detected_at,venue,currency,amount,note"
    assert lines[1].endswith(',-25.5,"\'=HYPERLINK(""http://evil"")"')  # text escaped
    assert len(seeded.client.get("/capital/export.csv?kind=ledger").text.splitlines()) == 7
    realized = seeded.client.get("/capital/export.csv?kind=realized").text.splitlines()
    assert realized[0] == (
        "closed_at,bot_id,symbol,quantity,average_cost,exit_price,fees,pnl,opened_at"
    )
    assert [line.split(",")[7] for line in realized[1:]] == ["38", "-12"]
    assert seeded.client.get("/capital/export.csv?kind=secrets").status_code == 422


def test_analytics_from_fills(seeded: Rig) -> None:
    (stats,) = seeded.client.get("/analytics/bots").json()
    # buys 1@100 and 1@120 (+1 fee each): avg cost 111; sells 1@150 (+38) and 1@100 (-12)
    assert stats["trades"] == 2
    assert stats["wins"] == 1
    assert D(stats["win_rate"]) == D("0.5")
    assert D(stats["realized_pnl"]) == D(26)
    assert D(stats["fees"]) == D(4)
    assert D(stats["gross_profit"]) == D(38)
    assert D(stats["gross_loss"]) == D(12)
    assert D(stats["profit_factor"]) == D(38) / D(12)
    assert D(stats["max_drawdown"]) == D(12)


def test_test_trades_stay_out_of_the_bots_numbers(seeded: Rig) -> None:
    buy, sell = _order("t1", "buy", "1", 4), _order("t2", "sell", "1", 5)
    buy.bot_id = sell.bot_id = TEST_BOT
    with Session(seeded.db) as s, s.begin():
        s.add_all([buy, sell])
        s.flush()
        s.add_all([_fill("tf1", "t1", "1", "100", 4), _fill("tf2", "t2", "1", "99", 5)])
    assert [b["bot_id"] for b in seeded.client.get("/analytics/bots").json()] == [BOT]
    assert TEST_BOT not in [b["id"] for b in seeded.client.get("/bots").json()]
    assert len(seeded.client.get("/fills").json()) == 6  # still in the account's own records


def test_a_bot_shows_its_test_trade_and_its_last_check(seeded: Rig) -> None:
    detail = seeded.client.get(f"/bots/{BOT}").json()
    assert detail["test_trade"] is None
    assert detail["last_check"] is None
    step = {"at": T0.isoformat(), "text": "Bought 0.0004 BTC/USD", "ok": True}
    seeded.ctx.snapshots.put(
        SNAPSHOT_KEY,
        {
            "id": "x",
            "bot_id": BOT,
            "symbol": "BTC/USD",
            "proposal_id": "p-new",
            "started_at": T0,
            "stage": "protecting",
            "since": T0,
            "steps": [step],
            "sells": 0,
        },
        T0,
    )

    def check(key: str, status: CommandStatus, symbol: str) -> None:
        r = seeded.client.post(f"/bots/{BOT}/run", headers=seeded.command_headers(key))
        assert r.status_code == 202
        seeded.ctx.commands.claim(seeded.clock.now())
        result = {"bot_id": BOT, "checked": {symbol: "no signal"}, "prices_to": None}
        seeded.ctx.commands.finish(r.json()["id"], status, result, seeded.clock.now())

    check("check-key-1", CommandStatus.DONE, "BTC/USD")
    check("check-key-2", CommandStatus.FAILED, "ETH/USD")
    detail = seeded.client.get(f"/bots/{BOT}").json()
    assert detail["test_trade"]["stage"] == "protecting"
    assert detail["test_trade"]["proposal_id"] == "p-new"
    assert [s["text"] for s in detail["test_trade"]["steps"]] == ["Bought 0.0004 BTC/USD"]
    assert detail["last_check"]["checked"] == {"BTC/USD": "no signal"}  # not the failed one
    other = seeded.client.get("/bots/eq-trend").json()
    assert other["test_trade"] is None
    assert other["last_check"] is None


def _fill_out(fid: str, side: str, qty: str, price: str, minute: int, *, coid: str) -> FillOut:
    return FillOut(
        fill_id=fid,
        client_order_id=coid,
        bot_id="b",
        symbol="X",
        side=side,
        quantity=D(qty),
        price=D(price),
        fee=D(0),
        at=T0 + timedelta(minutes=minute),
        fee_quantity=D(0),
    )


def test_analytics_edge_cases() -> None:
    assert bot_analytics([]) == []
    (only_buys,) = bot_analytics([_fill_out("1", "buy", "1", "10", 0, coid="a")])
    assert only_buys.trades == 0
    assert only_buys.win_rate is None
    assert only_buys.profit_factor is None
    # two fills of one exit order are one trade; an exit with nothing held realizes nothing
    stats = bot_analytics(
        [
            _fill_out("1", "buy", "2", "10", 0, coid="a"),
            _fill_out("2", "sell", "1", "12", 1, coid="x"),
            _fill_out("3", "sell", "1", "13", 2, coid="x"),
            _fill_out("4", "sell", "1", "50", 3, coid="y"),
        ]
    )[0]
    assert stats.trades == 2
    assert stats.realized_pnl == D(5)  # (12-10) + (13-10) + (50-50)
    assert stats.profit_factor is None  # no losing trade
    assert stats.max_drawdown == D(0)


def test_audit_page_and_verify(seeded: Rig) -> None:
    entries = seeded.client.get("/audit").json()
    assert entries[-1]["action"] == "user_created"
    older = seeded.client.get("/audit", params={"before": entries[0]["id"]}).json()
    assert len(older) == len(entries) - 1
    check = seeded.client.get("/audit/verify").json()
    assert check["ok"] is True
    assert check["broken_at"] is None
    assert check["entries"] == len(entries)
