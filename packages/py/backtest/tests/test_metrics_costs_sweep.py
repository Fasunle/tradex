import math
from datetime import timedelta
from decimal import Decimal

import numpy as np
import pytest

from tradex_backtest.costs import CostModel
from tradex_backtest.metrics import compute_metrics, max_drawdown
from tradex_backtest.simulator import BacktestResult, EquityPoint, Simulator, Trade
from tradex_backtest.sizing import EqualWeightSizer, SizingInput
from tradex_backtest.sweep import sweep
from tradex_core.market import InstrumentSpec
from tradex_quant.regime import RISK_ON
from tradex_quant.strategies import PullbackMeanReversion
from tradex_quant.testing import (
    T0,
)
from tradex_quant.testing import (
    flat_ohlc as flat_bars,
)
from tradex_quant.testing import (
    long_signal as long,
)
from tradex_quant.testing import (
    ohlc_series as series,
)

REF = series(flat_bars(1)).ref


def result(values: list[str], trades: list[Trade] | None = None, ppy: int = 365) -> BacktestResult:
    curve = [
        EquityPoint(T0 + timedelta(days=i), Decimal(v), Decimal(v) if i % 2 else Decimal(0))
        for i, v in enumerate(values)
    ]
    return BacktestResult("x", curve, trades or [], Decimal(100), Decimal(3), Decimal(200), ppy, [])


def trade(pnl: str) -> Trade:
    return Trade(
        REF, T0, T0, Decimal(1), Decimal(1), Decimal(1), Decimal(0), Decimal(pnl), "signal"
    )


def test_metrics_on_known_curve() -> None:
    m = compute_metrics(result(["110", "99", "121"], [trade("10"), trade("-5"), trade("15")]))
    assert m.total_return == pytest.approx(0.21)
    assert m.max_drawdown == pytest.approx(99 / 110 - 1)
    assert m.trades == 3
    assert m.win_rate == pytest.approx(2 / 3)
    assert m.profit_factor == pytest.approx(5.0)
    assert m.avg_trade == pytest.approx(20 / 3)
    assert m.exposure == pytest.approx(1 / 3)
    assert m.costs == 3.0
    assert m.days == 3
    assert m.sharpe != 0
    assert m.sortino != 0
    assert m.calmar != 0
    assert m.as_dict()["trades"] == 3


def test_metrics_edge_cases() -> None:
    flat_m = compute_metrics(result(["100", "100"]))
    assert (flat_m.sharpe, flat_m.sortino, flat_m.calmar, flat_m.win_rate) == (0.0, 0.0, 0.0, 0.0)
    assert compute_metrics(result(["101"], [trade("1")])).profit_factor == math.inf
    assert compute_metrics(result(["0"])).cagr == -1.0
    empty = compute_metrics(result([]))
    assert (empty.days, empty.exposure, empty.turnover, empty.cagr) == (0, 0.0, 0.0, 0.0)
    assert max_drawdown(np.array([])) == 0.0


def test_cost_model() -> None:
    c = CostModel(Decimal(10), Decimal(20), Decimal(1))
    assert c.buy_price(Decimal(100)) == Decimal("100.1")
    assert c.sell_price(Decimal(100)) == Decimal("99.9")
    assert c.commission(Decimal(10_000)) == Decimal(20)
    assert c.commission(Decimal(10)) == Decimal(1)
    odd = CostModel(Decimal(3), Decimal(0), Decimal(0))
    assert odd.buy_price(Decimal("1.00000000001")) == Decimal("1.0003000001")  # rounded up
    assert odd.sell_price(Decimal("1.00000000001")) == Decimal("0.9997")  # rounded down
    with pytest.raises(ValueError, match="slippage"):
        CostModel(slippage_bps=Decimal(-1))
    with pytest.raises(ValueError, match="commission"):
        CostModel(commission_bps=0.1)  # type: ignore[arg-type]


def test_equal_weight_sizer() -> None:
    spec = InstrumentSpec(REF, "USD", Decimal("0.01"), Decimal("0.1"), None)
    sizer = EqualWeightSizer(4)

    def req(**kw: object) -> SizingInput:
        base = {
            "signal": long(REF),
            "price": Decimal(10),
            "equity": Decimal(1000),
            "cash": Decimal(1000),
            "open_positions": 0,
            "regime": RISK_ON,
            "spec": spec,
        }
        return SizingInput(**(base | kw))  # type: ignore[arg-type]

    assert sizer.size(req()) == Decimal(25)
    assert sizer.size(req(cash=Decimal(55))) == Decimal("5.5")
    assert sizer.size(req(open_positions=4)) == 0
    assert sizer.size(req(cash=Decimal(0))) == 0
    assert sizer.size(req(price=Decimal(0))) == 0
    with pytest.raises(ValueError, match="max_positions"):
        EqualWeightSizer(0)


def test_sweep_runs_every_combination() -> None:
    s = series(flat_bars(30))
    rows = sweep(
        PullbackMeanReversion,
        {"entry_rsi": [5.0, 10.0], "horizon_bars": [3]},
        lambda strat: Simulator(strat, {s.ref: s}).run(),
    )
    assert [r.params for r in rows] == [
        {"entry_rsi": 5.0, "horizon_bars": 3},
        {"entry_rsi": 10.0, "horizon_bars": 3},
    ]
    assert all(r.metrics.trades == 0 for r in rows)
