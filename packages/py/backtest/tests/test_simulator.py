from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal

import pytest

from tradex_backtest.costs import CostModel
from tradex_backtest.simulator import BacktestConfig, BacktestResult, Simulator
from tradex_backtest.sizing import EqualWeightSizer
from tradex_core.market import AssetClass, InstrumentRef, InstrumentSpec
from tradex_quant.regime import RegimeModel
from tradex_quant.strategy import MarketContext, Signal
from tradex_quant.testing import (
    DAY as D,
)
from tradex_quant.testing import (
    T0,
)
from tradex_quant.testing import (
    ScriptedStrategy as Scripted,
)
from tradex_quant.testing import (
    flat_ohlc as flat_bars,
)
from tradex_quant.testing import (
    flat_signal as flat,
)
from tradex_quant.testing import (
    long_signal as long,
)
from tradex_quant.testing import (
    ohlc_series as series,
)
from tradex_risk.limits import LossLimits

NO_COST = {a: CostModel(slippage_bps=Decimal(0)) for a in AssetClass}


def once(
    ref: InstrumentRef, *, stop_hint: Decimal | None = None, horizon_bars: int | None = None
) -> Callable[[MarketContext], list[Signal]]:
    """Buy on the first decision only."""

    def plan(ctx: MarketContext) -> list[Signal]:
        if ctx.as_of != T0 + D:
            return []
        return [long(ref, stop_hint=stop_hint, horizon_bars=horizon_bars)]

    return plan


def test_fills_at_next_bar_open_with_costs() -> None:
    s = series(
        [("100", "100", "100", "100"), ("110", "112", "108", "111"), ("111", "111", "111", "111")]
    )
    costs = {AssetClass.CRYPTO: CostModel(Decimal(10), Decimal(25), Decimal(0))}
    cfg = BacktestConfig(initial_cash=Decimal(1000), costs=costs)
    res = Simulator(Scripted(once(s.ref)), {s.ref: s}, cfg, EqualWeightSizer(1)).run()
    t = res.trades[0]
    assert t.entry_ts == s.bars[1].ts  # decided at bar 0 close, filled at bar 1 open
    assert t.entry_price == Decimal("110.11")  # 110 * (1 + 10 bps)
    # size from the last known close (100): 1000 / 100 = 10 units, trimmed to cash at 110.11 + fee
    assert t.quantity < 10
    assert t.exit_reason == "end"
    assert res.costs_paid > 0
    assert res.equity_curve[-1].equity == res.initial_cash + sum(x.pnl for x in res.trades)


def test_quantity_rounds_down_to_lot_and_respects_spec() -> None:
    s = series([("3", "3", "3", "3")] * 3)
    spec = InstrumentSpec(s.ref, "USD", Decimal("0.01"), Decimal(1), None)
    cfg = BacktestConfig(initial_cash=Decimal(10), costs=NO_COST, specs={s.ref: spec})
    res = Simulator(Scripted(once(s.ref)), {s.ref: s}, cfg, EqualWeightSizer(1)).run()
    assert res.trades[0].quantity == Decimal(3)  # 10 / 3 = 3.33 -> 3
    assert res.assumptions == []


def test_stop_intrabar_and_gap() -> None:
    bars = [
        ("100", "100", "100", "100"),
        ("100", "101", "99", "100"),
        ("100", "100", "94", "95"),
        ("95", "95", "95", "95"),
    ]
    s = series(bars)
    cfg = BacktestConfig(costs=NO_COST)
    res = Simulator(Scripted(once(s.ref, stop_hint=Decimal("96"))), {s.ref: s}, cfg).run()
    assert res.trades[0].exit_reason == "stop"
    assert res.trades[0].exit_price == Decimal(96)
    gap = series(
        [
            ("100", "100", "100", "100"),
            ("100", "101", "99", "100"),
            ("90", "91", "89", "90"),
            ("90", "90", "90", "90"),
        ]
    )
    res = Simulator(Scripted(once(gap.ref, stop_hint=Decimal("96"))), {gap.ref: gap}, cfg).run()
    assert res.trades[0].exit_price == Decimal(90)  # gapped through: filled at the open


def test_stop_above_fill_is_ignored() -> None:
    s = series(flat_bars(4))
    res = Simulator(
        Scripted(once(s.ref, stop_hint=Decimal("150"))), {s.ref: s}, BacktestConfig(costs=NO_COST)
    ).run()
    assert res.trades[0].exit_reason == "end"


def test_time_exit_after_horizon() -> None:
    s = series(flat_bars(10))
    res = Simulator(
        Scripted(once(s.ref, horizon_bars=2)), {s.ref: s}, BacktestConfig(costs=NO_COST)
    ).run()
    t = res.trades[0]
    assert t.exit_reason == "time"
    assert t.entry_ts == s.bars[1].ts
    assert t.exit_ts == s.bars[3].ts  # held bars 1 and 2, exits at the next open


def test_flat_signal_exits_next_open() -> None:
    s = series([("100", "100", "100", "100")] * 3 + [("120", "120", "120", "120")] * 3)

    def plan(ctx: MarketContext) -> list:  # type: ignore[type-arg]
        if ctx.as_of == T0 + D:
            return [long(s.ref), long(s.ref)]  # duplicates are ignored while pending
        if ctx.as_of == T0 + 3 * D:
            return [flat(s.ref), long(s.ref)]
        return [flat(InstrumentRef("ZZZ", "test", AssetClass.CRYPTO))]  # unknown: ignored

    res = Simulator(
        Scripted(plan), {s.ref: s}, BacktestConfig(costs=NO_COST), EqualWeightSizer(1)
    ).run()
    assert [t.exit_reason for t in res.trades] == ["signal"]
    assert res.trades[0].exit_price == Decimal(120)
    assert res.trades[0].pnl > 0


def test_mixed_calendars_never_show_future_bars() -> None:
    crypto = series(flat_bars(10))
    weekdays = [
        T0 + timedelta(days=i, hours=5) for i in range(10) if (T0 + timedelta(days=i)).weekday() < 5
    ]
    stock = series(flat_bars(len(weekdays)), "SPY", AssetClass.EQUITY)
    stock = type(stock).from_bars(
        stock.ref,
        stock.timeframe,
        [
            type(b)(ts, b.open, b.high, b.low, b.close, b.volume)
            for b, ts in zip(stock.bars, weekdays, strict=True)
        ],
    )
    strat = Scripted(lambda ctx: [])
    Simulator(strat, {crypto.ref: crypto, stock.ref: stock}, BacktestConfig()).run()
    assert strat.seen
    for ctx in strat.seen:
        for s in ctx.series.values():
            assert all(s.available_at(i) <= ctx.as_of for i in range(len(s)))


def test_regime_off_halves_size_and_start_delays_decisions() -> None:
    s = series(flat_bars(10))
    down = series([(str(100 - i),) * 4 for i in range(10)], "IDX")
    cfg = BacktestConfig(
        costs=NO_COST,
        benchmark=down.ref,
        regime_model=RegimeModel(trend_ma=3, vol_window=2),
        start=T0 + 5 * D,
    )

    def plan(ctx: MarketContext) -> list:  # type: ignore[type-arg]
        return [long(s.ref)]

    strat = Scripted(plan)
    res = Simulator(strat, {s.ref: s, down.ref: down}, cfg, EqualWeightSizer(1)).run()
    assert min(c.as_of for c in strat.seen) == T0 + 5 * D
    assert strat.seen[0].regime.exposure_multiplier == 0.5
    assert res.trades[0].quantity == Decimal(50)  # 10,000 * 0.5 / 100


def test_regime_before_benchmark_history_is_risk_off() -> None:
    s = series(flat_bars(3))
    late = series(flat_bars(3), "IDX", start=T0 + 5 * D)
    cfg = BacktestConfig(costs=NO_COST, benchmark=late.ref, regime_model=RegimeModel())
    strat = Scripted(lambda ctx: [])
    Simulator(strat, {s.ref: s, late.ref: late}, cfg).run()
    assert strat.seen[0].regime.exposure_multiplier == 0.5


def test_insufficient_cash_skips_and_min_commission() -> None:
    s = series(flat_bars(3))
    costs = {AssetClass.CRYPTO: CostModel(Decimal(0), Decimal(0), Decimal(5))}
    cfg = BacktestConfig(initial_cash=Decimal(4), costs=costs)
    res = Simulator(Scripted(once(s.ref)), {s.ref: s}, cfg, EqualWeightSizer(1)).run()
    assert res.trades == []  # $4 can't even pay the $5 minimum commission
    assert res.equity_curve[-1].equity == Decimal(4)


def test_end_date_and_validation() -> None:
    s = series(flat_bars(10))
    res = Simulator(Scripted(lambda ctx: []), {s.ref: s}, BacktestConfig(end=T0 + 3 * D)).run()
    assert res.equity_curve[-1].ts == T0 + 3 * D
    with pytest.raises(ValueError, match="no price series"):
        Simulator(Scripted(lambda ctx: []), {})
    with pytest.raises(ValueError, match="initial_cash"):
        BacktestConfig(initial_cash=Decimal(0))
    usdt = series(flat_bars(2), "ETH/USDT")
    with pytest.raises(ValueError, match="quote currency"):
        Simulator(Scripted(lambda ctx: []), {s.ref: s, usdt.ref: usdt})
    with pytest.raises(ValueError, match="benchmark"):
        Simulator(Scripted(lambda ctx: []), {s.ref: s}, BacktestConfig(benchmark=usdt.ref))


def test_max_positions_respected() -> None:
    refs = [series(flat_bars(4), f"C{i}/USD") for i in range(4)]
    plan = lambda ctx: [long(r.ref) for r in refs]  # noqa: E731
    res = Simulator(
        Scripted(plan), {r.ref: r for r in refs}, BacktestConfig(costs=NO_COST), EqualWeightSizer(2)
    ).run()
    assert len(res.trades) == 2


def test_equity_curve_starts_at_first_decision() -> None:
    """Regression: warm-up bars before ``start`` must not count in the metrics period."""
    s = series(flat_bars(10))
    cfg = BacktestConfig(start=T0 + 6 * D)
    res = Simulator(Scripted(lambda ctx: []), {s.ref: s}, cfg).run()
    assert res.equity_curve[0].ts == T0 + 6 * D


# ------------------------------------------------------------------ loss limits (spec 015)


def _limited(
    bars: list[tuple[str, str, str, str]],
    *,
    stop_hint: Decimal | None = None,
    always: bool = False,
    **limits: str,
) -> BacktestResult:
    s = series(bars)
    cfg = BacktestConfig(
        costs=NO_COST, limits=LossLimits(**{k: Decimal(v) for k, v in limits.items()})
    )
    plan = (
        (lambda _ctx: [long(s.ref, stop_hint=stop_hint)])
        if always
        else once(s.ref, stop_hint=stop_hint)
    )
    return Simulator(Scripted(plan), {s.ref: s}, cfg, EqualWeightSizer(1)).run()


FLAT = ("100", "100", "100", "100")


def test_the_bots_own_stop_and_risk_per_trade_apply() -> None:
    res = _limited([FLAT, FLAT, ("100", "100", "98", "100"), FLAT])
    (t,) = res.trades
    assert t.quantity == 50  # $10,000 x 0.5% / $1
    assert (t.exit_reason, t.exit_price, t.pnl) == ("stop", Decimal(99), Decimal(-50))


@pytest.mark.parametrize(("hint", "price"), [("99.5", "99.5"), ("90", "99"), ("105", "99")])
def test_the_stop_closest_to_the_fill_wins(hint: str, price: str) -> None:
    res = _limited([FLAT, FLAT, ("100", "100", "80", "80"), FLAT], stop_hint=Decimal(hint))
    assert res.trades[0].exit_price == Decimal(price)


def test_a_gap_past_the_stop_loses_more_than_planned() -> None:
    res = _limited([FLAT, FLAT, ("90", "90", "90", "90"), FLAT])
    assert res.trades[0].pnl == -500  # 50 x $10: the stop can't promise the price


def test_the_daily_loss_closes_positions_and_trading_resumes_the_next_day() -> None:
    drop = ("100", "100", "95", "95.5")
    res = _limited(
        [FLAT, FLAT, drop, FLAT, FLAT, FLAT],
        always=True,
        stop_loss="0.10",
        risk_per_trade="0.02",
        daily_loss="0.005",
    )
    assert [t.exit_reason for t in res.trades] == ["loss limit", "end"]


def test_the_maximum_loss_ends_the_backtest() -> None:
    crash = ("90", "90", "90", "90")
    res = _limited([FLAT, FLAT, crash, FLAT, FLAT, FLAT], always=True, max_loss="0.05")
    assert len(res.trades) == 1
    assert res.assumptions[-1] == "maximum loss reached on 2024-01-04: no trades after it"


def test_a_tick_wider_than_the_stop_means_no_trade() -> None:
    s = series([FLAT] * 3)
    spec = InstrumentSpec(s.ref, "USD", Decimal(50), Decimal(1), None)
    cfg = BacktestConfig(costs=NO_COST, specs={s.ref: spec}, limits=LossLimits())
    assert Simulator(Scripted(once(s.ref)), {s.ref: s}, cfg).run().trades == []
