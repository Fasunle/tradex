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
    seeded.clock.advance(timedelta(minutes=4))
    seeded.client.get("/auth/me")
    assert seeded.client.get("/portfolio").json()["stale"] is True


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
