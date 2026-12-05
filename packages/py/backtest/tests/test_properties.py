from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from tradex_backtest.costs import CostModel
from tradex_backtest.simulator import BacktestConfig, Simulator
from tradex_backtest.sizing import EqualWeightSizer
from tradex_core.market import AssetClass
from tradex_quant.strategy import MarketContext
from tradex_quant.testing import (
    ScriptedStrategy as Scripted,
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

steps = st.lists(
    st.tuples(st.integers(-8, 8), st.integers(0, 4), st.integers(0, 4)), min_size=3, max_size=40
)
actions = st.lists(st.sampled_from(["buy", "sell", "none"]), min_size=40, max_size=40)


@settings(max_examples=60, deadline=None)
@given(steps, actions, st.integers(0, 50), st.integers(1, 3))
def test_cash_never_negative_and_equity_reconciles(path, plan, fee_bps, max_pos) -> None:  # type: ignore[no-untyped-def]
    price = Decimal(100)
    bars = []
    for move, up, down in path:
        close = max(price * (1 + Decimal(move) / 100), Decimal(1))
        hi = max(price, close) * (1 + Decimal(up) / 100)
        lo = min(price, close) * (1 - Decimal(down) / 100)
        bars.append((str(price), str(hi), str(lo), str(close)))
        price = close
    s = series(bars)
    calls = iter(plan)

    def strat_plan(ctx: MarketContext) -> list:  # type: ignore[type-arg]
        act = next(calls, "none")
        if act == "buy":
            return [long(s.ref, stop_hint=Decimal(50), horizon_bars=3)]
        return [flat(s.ref)] if act == "sell" else []

    costs = {AssetClass.CRYPTO: CostModel(Decimal(10), Decimal(fee_bps), Decimal(1))}
    cfg = BacktestConfig(initial_cash=Decimal(1000), costs=costs)
    sim = Simulator(Scripted(strat_plan), {s.ref: s}, cfg, EqualWeightSizer(max_pos))
    res = sim.run()
    assert all(p.equity - p.invested >= 0 for p in res.equity_curve)  # cash
    assert res.equity_curve[-1].invested == 0
    assert res.equity_curve[-1].equity == cfg.initial_cash + sum(t.pnl for t in res.trades)
