"""Closed trades from fills (spec 012): average cost per bot and symbol, buy fees in the cost,
exit fees out of the P&L, one trade per exit order."""

from datetime import timedelta
from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from tradex_api.bot_view import opened_at
from tradex_api.queries import bot_analytics
from tradex_api.schemas import FillOut
from tradex_api.testing import T0
from tradex_api.trades import ClosedTrade, Rules
from tradex_api.trades import closed_trades as trades_of
from tradex_core.market import AssetClass, InstrumentRef, InstrumentSpec

D = Decimal
BTC = InstrumentRef("BTC/USD", "alpaca", AssetClass.CRYPTO)


def rules(lot: str, least: str | None = None) -> Rules:
    smallest = D(least) if least else None
    return {"BTC/USD": InstrumentSpec(BTC, "USD", D("0.01"), D(lot), None, smallest)}


FINE = rules("0.000000001")


def closed_trades(fills: list[FillOut], using: Rules = FINE) -> list[ClosedTrade]:
    return trades_of(fills, using)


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
        fee_quantity=D(0),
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


def test_a_fee_taken_in_the_coin_is_in_the_cost_once_and_shown_in_dollars() -> None:
    """The test trade of 2026-12-31 (spec 020), sold again at the same price."""
    price = D("51023.54")
    bought = fill("1", "buy", "0.000391988", str(price), 0, coid="e")
    bought = bought.model_copy(update={"fee_quantity": D("0.00000098")})
    sold = fill("2", "sell", "0.000391008", str(price), 1, coid="x")
    again = fill("3", "buy", "1", "10", 2, coid="e2")
    last = fill("4", "sell", "1", "11", 3, coid="x2")
    first, second = closed_trades([bought, sold, again, last])
    assert abs(first.pnl + D("0.00000098") * price) < D("1e-20")
    assert second.opened_at == again.at  # nothing was left of the first holding
    assert second.pnl == 1
    (stats,) = bot_analytics([bought, sold])
    assert stats.fees == D("0.00000098") * price


def _coin_buy(fid: str, minute: int, fee: str) -> FillOut:
    bought = fill(fid, "buy", "1", "100", minute, coid=f"e{fid}")
    return bought.model_copy(update={"fee_quantity": D(fee)})


def test_the_clock_starts_again_after_a_normal_crypto_trade() -> None:
    first, again = _coin_buy("1", 0, "0.0025"), _coin_buy("3", 100, "0.0025")
    sold = fill("2", "sell", "0.9975", "100", 50, coid="x")
    assert opened_at([first, sold, again], FINE) == {("b", "BTC/USD"): again.at}
    assert opened_at([first, sold], FINE) == {}


def test_a_remainder_too_small_to_sell_does_not_keep_a_trade_open() -> None:
    """Sold with the 0.25% fee assumed, but 0.15% was taken: 0.001 is left. Whether that's still
    a position follows the engine's rule: could the venue sell it?"""
    small = rules("0.000000001", "0.002")
    first, again = _coin_buy("1", 0, "0.0015"), _coin_buy("3", 100, "0.0015")
    sold = fill("2", "sell", "0.9975", "100", 50, coid="x1")
    last = fill("4", "sell", "0.9995", "100", 150, coid="x2")
    assert opened_at([first, sold], small) == {}
    assert opened_at([first, sold, again], small) == {("b", "BTC/USD"): again.at}
    for unsellable in (FINE, {}):  # 0.001 can be sold here; without rules every rest counts
        assert opened_at([first, sold, again], unsellable) == {("b", "BTC/USD"): first.at}
    one, two = closed_trades([first, sold, again, last], small)
    assert (one.opened_at, two.opened_at) == (first.at, again.at)
    assert abs(one.pnl + two.pnl + D("0.003") * 100) < D("1e-20")  # the money is all still there


def test_a_rest_below_the_lot_step_is_closed_even_if_it_exceeds_the_fee() -> None:
    lots = rules("0.0001")
    first = fill("1", "buy", "0.0101", "100", 0, coid="e")
    first = first.model_copy(update={"fee_quantity": D("0.00002525")})
    sold = fill("2", "sell", "0.0100", "100", 1, coid="x1")  # 0.00007475 is left
    again = _coin_buy("3", 60 * 24 * 30, "0.0025")
    last = fill("4", "sell", "0.5", "100", 60 * 24 * 31, coid="x2")
    assert opened_at([first, sold], lots) == {}
    assert closed_trades([first, sold, again, last], lots)[1].opened_at == again.at


def test_a_small_rest_of_a_stock_position_is_still_that_position() -> None:
    first = fill("1", "buy", "1000", "10", 0, coid="e")
    most = fill("2", "sell", "999", "10", 1, coid="x")
    assert opened_at([first, most], FINE) == {("b", "BTC/USD"): first.at}
