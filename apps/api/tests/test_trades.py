"""Closed trades from fills (spec 012): average cost per bot and symbol, buy fees in the cost,
exit fees out of the P&L, one trade per exit order."""

from datetime import timedelta
from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from tradex_api.queries import bot_analytics
from tradex_api.schemas import FillOut
from tradex_api.testing import T0
from tradex_api.trades import closed_trades

D = Decimal


def fill(
    fid: str, side: str, qty: str, price: str, minute: int, *, coid: str, fee: str = "0"
) -> FillOut:
    return FillOut(
        fill_id=fid,
        client_order_id=coid,
        bot_id="b",
        symbol="BTC/USD",
        side=side,
        quantity=D(qty),
        price=D(price),
        fee=D(fee),
        at=T0 + timedelta(minutes=minute),
    )


def test_one_trade_per_exit_order_with_its_cost_and_hold_time() -> None:
    trades = closed_trades(
        [
            fill("1", "buy", "1", "100", 0, coid="e1", fee="1"),
            fill("2", "buy", "1", "120", 5, coid="e2", fee="1"),
            fill("3", "sell", "0.5", "150", 10, coid="x1", fee="0.5"),
            fill("4", "sell", "0.5", "151", 11, coid="x1", fee="0.5"),
            fill("5", "sell", "1", "100", 20, coid="x2", fee="1"),
        ]
    )
    first, second = trades
    assert (first.exit_order_id, first.quantity, first.average_cost) == ("x1", D(1), D(111))
    assert first.exit_price == D("150.5")  # volume-weighted over its two fills
    assert first.fees == D(1)
    assert first.pnl == D("0.5") * 39 + D("0.5") * 40 - 1  # 38.5
    assert first.opened_at == T0
    assert first.closed_at == T0 + timedelta(minutes=11)
    assert second.pnl == D(100) - 111 - 1
    assert second.opened_at == T0  # the holding has been open since the first buy


def test_a_new_holding_after_a_flat_one_starts_its_own_clock() -> None:
    trades = closed_trades(
        [
            fill("1", "buy", "1", "10", 0, coid="e1"),
            fill("2", "sell", "1", "11", 1, coid="x1"),
            fill("3", "buy", "1", "10", 30, coid="e2"),
            fill("4", "sell", "1", "9", 40, coid="x2"),
        ]
    )
    assert [t.opened_at for t in trades] == [T0, T0 + timedelta(minutes=30)]
    assert [t.pnl for t in trades] == [D(1), D(-1)]


def test_an_exit_with_nothing_held_realizes_nothing() -> None:
    (trade,) = closed_trades([fill("1", "sell", "1", "50", 0, coid="x")])
    assert trade.pnl == 0
    assert trade.opened_at is None


fills = st.lists(
    st.tuples(st.sampled_from(["buy", "sell"]), st.integers(1, 5), st.integers(1, 200)),
    min_size=1,
    max_size=30,
)


@given(fills)
def test_trades_add_up_to_the_bot_analytics(raw: list[tuple[str, int, int]]) -> None:
    history = [
        fill(str(i), side, str(q), str(p), i, coid=f"o{i}", fee="0.1")
        for i, (side, q, p) in enumerate(raw)
    ]
    trades = closed_trades(history)
    stats = bot_analytics(history)
    total = sum((t.pnl for t in trades), start=D(0))
    assert total == (stats[0].realized_pnl if stats else D(0))
    assert len(trades) == (stats[0].trades if stats else 0)
