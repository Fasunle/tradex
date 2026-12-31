"""Analytics maths (spec 012 D4): hand-computed trades plus property tests."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tradex_api.analytics import (
    attribution,
    combine,
    correlation,
    exposure,
    monthly,
    return_stats,
    rolling_sharpe,
    slippage_bps,
    trade_stats,
)
from tradex_api.bot_health import DayPnl
from tradex_api.schemas import FillOut, PositionOut
from tradex_api.trades import ClosedTrade

D = Decimal
T0 = datetime(2026, 11, 2, 12, tzinfo=UTC)


def trade(
    pnl: str, *, bot: str = "b", symbol: str = "BTC/USD", hours: int = 10, fees: str = "1"
) -> ClosedTrade:
    return ClosedTrade(
        bot_id=bot,
        symbol=symbol,
        exit_order_id=f"x{pnl}{bot}{symbol}{hours}",
        opened_at=T0,
        closed_at=T0 + timedelta(hours=hours),
        quantity=D(1),
        average_cost=D(100),
        exit_price=D(100) + D(pnl),
        fees=D(fees),
        pnl=D(pnl),
    )


def test_trade_stats_by_hand() -> None:
    s = trade_stats(
        [trade("30", hours=10), trade("-10", hours=20), trade("20", hours=30), trade("0", hours=40)]
    )
    assert (s.trades, s.wins, s.losses) == (4, 2, 1)
    assert s.win_rate == D("0.500000")
    assert s.realized_pnl == D(40)
    assert s.gross_profit == D(50)
    assert s.gross_loss == D(10)
    assert s.profit_factor == D("5.000000")
    assert s.average_win == D(25)
    assert s.average_loss == D(-10)
    assert s.expectancy == D(10)
    assert s.average_hold_hours == D("25.00")
    assert s.fees == D(4)
    assert s.costs_share == D("0.090909")  # 4 / (40 + 4)


def test_trade_stats_with_no_trades_or_no_losers() -> None:
    empty = trade_stats([])
    assert (empty.trades, empty.win_rate, empty.profit_factor, empty.expectancy) == (
        0,
        None,
        None,
        None,
    )
    assert (empty.average_win, empty.average_loss, empty.average_hold_hours, empty.costs_share) == (
        None,
        None,
        None,
        None,
    )
    winners = trade_stats([trade("5", fees="0")])
    assert winners.profit_factor is None  # no losing trade: undefined, not infinite
    assert winners.costs_share == D("0.000000")
    unknown_open = trade_stats([replace(trade("1"), opened_at=None)])
    assert unknown_open.average_hold_hours is None


def _fill(side: str, price: str, fid: str = "f") -> FillOut:
    return FillOut(
        fill_id=fid,
        client_order_id=fid,
        bot_id="b",
        symbol="BTC/USD",
        side=side,
        quantity=D(1),
        price=D(price),
        fee=D(0),
        at=T0,
        fee_quantity=D(0),
    )


def test_slippage_vs_limit_in_basis_points() -> None:
    # Buy at 100.1 vs a 100 limit: 10 bps worse. Sell at 99.9 vs 100: 10 bps worse.
    # Buy at 99.8 vs 100: 20 bps better. A market order (no limit) is skipped.
    got = slippage_bps(
        [
            (_fill("buy", "100.1"), D(100)),
            (_fill("sell", "99.9"), D(100)),
            (_fill("buy", "99.8"), D(100)),
            (_fill("buy", "50"), None),
            (_fill("buy", "50"), D(0)),
        ]
    )
    assert got == (D("0.00"), 3)
    assert slippage_bps([]) == (None, 0)


def test_attribution_sums_to_the_total() -> None:
    trades = [trade("30", bot="a"), trade("-10", bot="b"), trade("5", bot="a", symbol="ETH/USD")]
    rows = attribution(trades, lambda t: t.bot_id)
    assert [(r.key, r.pnl, r.trades) for r in rows] == [("a", D(35), 2), ("b", D(-10), 1)]


def test_combine_weights_by_allocation_per_day() -> None:
    d1, d2 = date(2026, 11, 1), date(2026, 11, 2)
    days = [
        DayPnl(d1, D(10), D(1000)),
        DayPnl(d1, D(-5), D(500)),
        DayPnl(d2, D(3), D(0)),
        DayPnl(d2, D(1), D(100)),
    ]
    got = combine(days)
    assert [d for d, _ in got] == [d1, d2]
    assert [r for _, r in got] == pytest.approx([5 / 1500, 4 / 100])
    assert combine([DayPnl(d1, D(1), D(0))]) == []


def test_return_stats() -> None:
    s = return_stats([0.01, -0.02, 0.03, 0.0])
    assert s.days == 4
    assert s.total_return == D("0.019494")  # 1.01 * 0.98 * 1.03 - 1
    assert s.max_drawdown == D("0.020000")
    assert s.volatility is not None
    assert s.sharpe is not None
    assert s.sharpe > 0
    flat = return_stats([0.0, 0.0])
    assert (flat.sharpe, flat.total_return) == (None, D("0.000000"))
    assert return_stats([]).total_return is None
    assert return_stats([0.01]).volatility is None


def test_monthly_compounds_within_a_month() -> None:
    rows = monthly([(date(2026, 10, 31), 0.1), (date(2026, 11, 1), 0.1), (date(2026, 11, 2), -0.5)])
    assert rows == [("2026-10", D("0.100000")), ("2026-11", D("-0.450000"))]


def test_rolling_sharpe_needs_a_full_window() -> None:
    dated = [(date(2026, 11, 1) + timedelta(days=i), 0.01 if i % 2 else -0.005) for i in range(5)]
    got = rolling_sharpe(dated, window=3)
    assert [d for d, _ in got] == [dated[i][0] for i in (2, 3, 4)]
    assert all(v is not None for _, v in got)
    assert rolling_sharpe(dated, window=10) == []
    assert (
        rolling_sharpe([(date(2026, 11, 1) + timedelta(days=i), 0.0) for i in range(3)], window=3)
        == []
    )


def test_correlation_needs_two_bots_with_enough_shared_days() -> None:
    days = [date(2026, 11, 1) + timedelta(days=i) for i in range(25)]
    a = {d: (i % 3) * 0.01 for i, d in enumerate(days)}
    b = {d: -(i % 3) * 0.01 for i, d in enumerate(days)}
    got = correlation({"a": a, "b": b}, min_days=20)
    assert got is not None
    names, matrix = got
    assert names == ["a", "b"]
    assert matrix[0][0] == D("1.000000")
    assert matrix[0][1] == D("-1.000000") == matrix[1][0]
    assert correlation({"a": a}, min_days=20) is None
    assert correlation({"a": a, "b": dict(list(b.items())[:5])}, min_days=20) is None
    flat = correlation({"a": a, "c": dict.fromkeys(days, 0.0)}, min_days=20)
    assert flat is not None
    assert flat[1][0][1] is None  # no variance, no correlation


def _pos(market: str, qty: str, price: str | None) -> PositionOut:
    return PositionOut(
        bot_id="b",
        symbol="X",
        venue="alpaca",
        asset_class=market,
        quantity=D(qty),
        average_price=D(1),
        last_price=None if price is None else D(price),
        unrealized_pnl=None,
        stop=None,
    )


def test_exposure_by_market_at_last_price_or_cost() -> None:
    rows = exposure(
        [_pos("crypto", "2", "30"), _pos("equity", "1", "40"), _pos("crypto", "1", None)]
    )
    assert [(r.market, r.value, r.share) for r in rows] == [
        ("crypto", D(61), D("0.603960")),
        ("equity", D(40), D("0.396040")),
    ]
    assert exposure([]) == []


@given(st.lists(st.integers(-1000, 1000), max_size=30))
def test_trade_stat_invariants(pnls: list[int]) -> None:
    trades = [trade(str(p), hours=i) for i, p in enumerate(pnls)]
    s = trade_stats(trades)
    assert s.realized_pnl == sum((D(p) for p in pnls), D(0))
    assert s.wins + s.losses <= s.trades
    if s.win_rate is not None:
        assert 0 <= s.win_rate <= 1
    if s.profit_factor is not None:
        assert s.profit_factor >= 0
    rows = attribution(trades, lambda t: "even" if t.pnl % 2 == 0 else "odd")
    assert sum((r.pnl for r in rows), D(0)) == s.realized_pnl
