"""``/journal`` (spec 019): decisions joined with orders, proposals and fills."""

import csv
import io
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy.orm import Session

from tradex_api.testing import T0, Rig
from tradex_core.market import AssetClass
from tradex_db.models import FillRow, Instrument, OrderRow, ProposalRow, TradeDecisionRow
from tradex_db.paper_test import TEST_BOT

D = Decimal


def decision(n: int, *, bot: str = "b1", intent: str = "entry", **over: Any) -> TradeDecisionRow:
    values: dict[str, Any] = {
        "at": T0 + timedelta(hours=n),
        "bot_id": bot,
        "strategy": "pullback_mr",
        "params": {"entry_rsi": 10},
        "symbol": "BTC/USD",
        "asset_class": "crypto",
        "intent": intent,
        "price": D(100),
        "stop": D(95),
        "strength": D("0.5"),
        "reason": "RSI(2) 4.0 in uptrend",
        "regime": "risk_on",
        "facts": {"rsi_2": float(n), "return_60": None},
        "outcome": "sent",
        "detail": "buy order sent for 1",
        "reservation_id": f"r{bot}{n}" if intent == "entry" else None,
        "client_order_id": f"{bot}-{n}-{'buy' if intent == 'entry' else 'sell'}",
    }
    return TradeDecisionRow(**{**values, **over})


def order(n: int, side: str, bot: str = "b1", **over: Any) -> OrderRow:
    when = T0 + timedelta(hours=n, minutes=0 if side == "buy" else 30)
    values: dict[str, Any] = {
        "client_order_id": f"{bot}-{n}-{side}",
        "bot_id": bot,
        "symbol": "BTC/USD",
        "venue": "alpaca",
        "asset_class": "crypto",
        "side": side,
        "role": "entry" if side == "buy" else "exit",
        "order_type": "limit",
        "quantity": D(1),
        "limit_price": D(100),
        "stop_price": None,
        "attach_stop": D(95) if side == "buy" else None,
        "reservation_id": f"r{bot}{n}" if side == "buy" else None,
        "status": "filled",
        "broker_order_id": None,
        "filled_quantity": D(1),
        "notional_filled": D(0),
        "fees": D(0),
        "detail": "",
        "created_at": when,
        "updated_at": when,
    }
    return OrderRow(**{**values, **over})


def fill(n: int, side: str, price: str, bot: str = "b1") -> FillRow:
    return FillRow(
        fill_id=f"f-{bot}-{n}-{side}",
        client_order_id=f"{bot}-{n}-{side}",
        quantity=D(1),
        price=D(price),
        fee=D(0),
        at=T0 + timedelta(hours=n, minutes=0 if side == "buy" else 30),
    )


def trade(n: int, sell: str, bot: str = "b1", **exit_over: Any) -> list[Any]:
    return [
        order(n, "buy", bot),
        fill(n, "buy", "100", bot),
        order(n, "sell", bot, **exit_over),
        fill(n, "sell", sell, bot),
    ]


def add(rig: Rig, *rows: Any) -> None:
    with Session(rig.db) as s, s.begin():
        s.add_all(rows)


def journal(rig: Rig, **params: Any) -> dict[str, Any]:
    r = rig.client.get("/journal", params=params)
    assert r.status_code == 200
    return dict(r.json())


def test_needs_a_session(rig: Rig) -> None:
    assert rig.client.get("/journal").status_code == 401
    assert rig.client.get("/journal/export.csv").status_code == 401


def test_nothing_yet(signed_in: Rig) -> None:
    body = journal(signed_in)
    assert (body["won"], body["lost"], body["trades"], body["missed"]) == (0, 0, [], [])
    assert body["comparison"] == []


def test_wins_and_losses_with_why_and_the_market(signed_in: Rig) -> None:
    rig = signed_in
    add(
        rig,
        decision(1),
        *trade(1, "110"),
        decision(1, intent="exit", reason="reverted"),
        decision(2),
        *trade(2, "95", role="stop"),
        *trade(3, "100"),  # opened before the journal, closed by hand, at the same price
    )
    body = journal(rig)
    assert (body["won"], body["lost"], body["even"], D(body["pnl"])) == (1, 1, 1, D(5))
    old, lost, won = body["trades"]
    assert (won["result"], D(won["pnl"]), won["pnl_pct"]) == ("won", D(10), "0.100000")
    assert (won["r_multiple"], won["hold_hours"]) == ("2.00", "0.50")
    assert (won["entry_reason"], won["exit_reason"]) == ("RSI(2) 4.0 in uptrend", "reverted")
    assert (won["strategy"], won["params"], won["facts"]["rsi_2"]) == (
        "pullback_mr",
        {"entry_rsi": 10},
        1.0,
    )
    assert (lost["result"], lost["r_multiple"], lost["exit_reason"]) == (
        "lost",
        "-1.00",
        "stop loss",
    )
    assert (old["result"], old["entry_reason"], old["strategy"], old["facts"]) == (
        "even",
        None,
        None,
        {},
    )
    assert old["exit_reason"] == "closed by you or by a loss limit"
    only = journal(rig, result="lost")
    assert [t["result"] for t in only["trades"]] == ["lost"]
    assert only["won"] == 1  # the totals still cover everything
    assert len(journal(rig, limit=1)["trades"]) == 1


def test_missed_buys_show_what_finally_happened(signed_in: Rig) -> None:
    rig = signed_in
    proposal = ProposalRow(
        id="rb13",
        bot_id="b1",
        symbol="BTC/USD",
        venue="alpaca",
        asset_class="crypto",
        quantity=D(1),
        entry_price=D(100),
        stop=D(95),
        reason="x",
        status="expired",
        decided_by=None,
        detail="",
        client_order_id=None,
        created_at=T0,
        expires_at=T0,
    )
    add(
        rig,
        decision(1, reservation_id=None, outcome="refused", detail="not sent: halted"),
        decision(2),
        order(2, "buy", status="canceled", filled_quantity=D(0)),
        decision(3, outcome="waiting", detail="wants to buy: waiting for your approval"),
        proposal,
        decision(4),
        order(4, "buy"),
        fill(4, "buy", "100"),  # bought and still held: neither closed nor missed
        decision(5, bot="b2", reservation_id=None, outcome="skipped"),
        decision(6, intent="exit"),
    )
    body = journal(rig, bot="b1")
    assert [(m["outcome"], m["detail"]) for m in body["missed"]] == [
        ("expired", "wants to buy: waiting for your approval"),
        ("canceled", "the order was not filled"),
        ("refused", "not sent: halted"),
    ]
    assert body["trades"] == []
    assert journal(rig)["missed_total"] == 4


def test_test_trades_are_left_out(signed_in: Rig) -> None:
    add(signed_in, *trade(1, "90", bot=TEST_BOT))
    assert journal(signed_in)["lost"] == 0


@pytest.mark.parametrize(("losses", "rows"), [(9, 0), (10, 1)])
def test_winners_and_losers_are_compared_once_there_are_enough(
    signed_in: Rig, losses: int, rows: int
) -> None:
    for n in range(10):
        add(signed_in, decision(n), *trade(n, "110"))
    for n in range(20, 20 + losses):
        add(signed_in, decision(n), *trade(n, "90"))
    got = journal(signed_in)["comparison"]
    assert len(got) == rows  # return_60 is unknown everywhere, so it is never compared
    if rows:
        assert got == [{"fact": "rsi_2", "won": 4.5, "lost": 24.5}]


def test_the_export_has_a_labelled_row_per_trade_and_missed_buy(signed_in: Rig) -> None:
    rig = signed_in
    add(
        rig,
        decision(1, reason="=1+1"),
        *trade(1, "110"),
        decision(2, reservation_id=None, outcome="refused", detail="not sent: halted"),
        *trade(3, "90"),
    )
    r = rig.client.get("/journal/export.csv")
    assert r.headers["content-type"].startswith("text/csv")
    assert "tradex-journal-" in r.headers["content-disposition"]
    won, missed, old = csv.DictReader(io.StringIO(r.text))
    assert (won["result"], won["pnl"], won["fact_rsi_2"], won["param_entry_rsi"]) == (
        "won",
        "10",
        "1.0",
        "10",
    )
    assert won["entry_reason"] == "'=1+1"  # never a formula
    assert won["fact_return_60"] == ""
    assert (missed["result"], missed["pnl"], missed["outcome"]) == (
        "missed",
        "",
        "refused: not sent: halted",
    )
    assert (old["result"], old["fact_rsi_2"], old["param_entry_rsi"]) == ("lost", "", "")


def test_a_rest_too_small_to_sell_does_not_join_two_trades(signed_in: Rig) -> None:
    """The trading rules come from the stored instruments (spec 020)."""
    first, bought, sold, sale = trade(1, "110")
    sale.quantity = D("0.99995")
    add(signed_in, first, bought, sold, sale, *trade(2, "120"))
    assert [t["hold_hours"] for t in journal(signed_in)["trades"]] == ["1.50", "0.50"]
    rule = Instrument(
        symbol="BTC/USD",
        venue="alpaca",
        asset_class=AssetClass.CRYPTO,
        quote_currency="USD",
        tick_size=D("0.01"),
        lot_step=D("0.0001"),
    )
    elsewhere = Instrument(
        symbol="BTC/USD",
        venue="kraken",
        asset_class=AssetClass.CRYPTO,
        quote_currency="USD",
        tick_size=D("0.01"),
        lot_step=D("0.00000001"),
    )
    add(signed_in, rule, elsewhere)
    assert [t["hold_hours"] for t in journal(signed_in)["trades"]] == ["0.50", "0.50"]
