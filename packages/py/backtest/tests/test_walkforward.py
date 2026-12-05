import math
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

import pytest

from tradex_backtest.costs import CostModel
from tradex_backtest.metrics import Metrics
from tradex_backtest.simulator import BacktestConfig, BacktestResult, EquityPoint
from tradex_backtest.sizing import EqualWeightSizer
from tradex_backtest.sweep import SweepRow
from tradex_backtest.walkforward import (
    Fold,
    WalkForwardConfig,
    WalkForwardResult,
    fold_windows,
    grid_combinations,
    stitch,
    walk_forward,
)
from tradex_core.market import AssetClass
from tradex_quant.strategy import Direction, MarketContext, Signal
from tradex_quant.testing import DAY, T0, close_series

D = Decimal
NO_COST = dict.fromkeys(AssetClass, CostModel(D(0), D(0), D(0)))
RISING = close_series([100 * 1.002**i for i in range(300)], "BTC/USD")
CFG = BacktestConfig(initial_cash=D(1000), costs=NO_COST)
SEEN: list[tuple[bool, datetime]] = []


@dataclass
class Toy:
    """Holds the asset when ``buy`` is True; records every decision time it sees."""

    buy: bool = True
    id: str = "toy"
    seen: list[datetime] = field(default_factory=list)

    def generate(self, ctx: MarketContext) -> list[Signal]:
        SEEN.append((self.buy, ctx.as_of))
        d = Direction.LONG if self.buy else Direction.FLAT
        return [Signal(RISING.ref, d, 1.0, "toy", self.id)]


def test_config_validation() -> None:
    for kwargs in ({"train_days": 0}, {"test_days": 0}, {"objective": "luck"}, {"min_trades": -1}):
        with pytest.raises(ValueError, match=r"\w"):
            WalkForwardConfig(**kwargs)


def test_grid_combinations_in_grid_order() -> None:
    assert grid_combinations({"a": [1, 2], "b": ["x"]}) == [{"a": 1, "b": "x"}, {"a": 2, "b": "x"}]
    assert grid_combinations({}) == [{}]


def test_fold_windows_roll_by_test_length_and_truncate_the_last() -> None:
    w = fold_windows(T0, T0 + 100 * DAY, WalkForwardConfig(train_days=30, test_days=20))
    assert w[0] == (T0, T0 + 30 * DAY, T0 + 30 * DAY, T0 + 50 * DAY)
    assert w[1][0] == T0 + 20 * DAY
    assert w[-1][3] == T0 + 100 * DAY
    assert len(w) == 4
    assert all(tr_end == te_start for _, tr_end, te_start, _ in w)
    assert fold_windows(T0, T0 + 30 * DAY, WalkForwardConfig(train_days=30, test_days=5)) == []


def test_walk_forward_picks_on_train_and_never_peeks_at_test() -> None:
    SEEN.clear()
    wf = WalkForwardConfig(train_days=60, test_days=60)
    res = walk_forward(
        Toy,
        {"buy": [False, True]},
        {RISING.ref: RISING},
        CFG,
        wf=wf,
        sizer_factory=lambda: EqualWeightSizer(1),
        first=T0 + 30 * DAY,
    )
    assert res.strategy_id == "toy"
    assert len(res.folds) == 4  # tests from day 90 every 60 days; the last one is shorter
    for f in res.folds:
        assert f.params == {"buy": True}  # holding a rising asset wins in sample
        assert len(f.train_rows) == 2
        assert f.test.total_return > 0
    assert res.metrics.total_return > 0
    assert res.in_sample_score > 0
    assert math.isfinite(res.out_of_sample_score)
    assert res.param_counts() == {"buy": {True: 4}}
    # stitched curve covers the test windows only, in order
    ts = [p.ts for p in res.oos.equity_curve]
    assert ts == sorted(ts)
    assert ts[0] >= res.folds[0].test_start
    # no run decided after its window ended
    assert max(t for _, t in SEEN) <= res.folds[-1].test_end


def test_min_trades_and_fallback() -> None:
    wf = WalkForwardConfig(train_days=60, test_days=60, min_trades=1000)
    res = walk_forward(
        Toy,
        {"buy": [False, True]},
        {RISING.ref: RISING},
        CFG,
        wf=wf,
        sizer_factory=lambda: EqualWeightSizer(1),
        first=T0 + 30 * DAY,
    )
    assert res.folds  # nothing eligible: all rows considered, best still chosen
    assert res.folds[0].params == {"buy": True}


def test_errors() -> None:
    kw = {"wf": WalkForwardConfig(), "sizer_factory": lambda: EqualWeightSizer(1)}
    with pytest.raises(ValueError, match="grid"):
        walk_forward(Toy, {"buy": []}, {RISING.ref: RISING}, CFG, **kw)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="price series"):
        walk_forward(Toy, {"buy": [True]}, {}, CFG, **kw)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="too short"):
        walk_forward(Toy, {"buy": [True]}, {RISING.ref: RISING}, CFG, **kw)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="nothing"):
        stitch([])


def _result(values: list[str], costs: str = "1", start: int = 0) -> BacktestResult:
    curve = [EquityPoint(T0 + (start + i) * DAY, D(v), D(0)) for i, v in enumerate(values)]
    return BacktestResult("s", curve, [], D(100), D(costs), D(10), 365, ["a"])


def test_stitch_chains_equity_and_scales_amounts() -> None:
    out = stitch([_result(["100", "110"]), _result(["100", "50"], costs="2", start=2)])
    assert [p.equity for p in out.equity_curve] == [D(100), D(110), D(110), D(55)]
    assert out.costs_paid == D("3.2")  # 1 + 2 x 1.1
    assert out.traded_notional == D(21)
    assert out.assumptions == ["a"]
    assert out.initial_cash == D(100)


def test_stitch_tolerates_an_empty_fold() -> None:
    empty = BacktestResult("s", [], [], D(100), D(0), D(0), 365, [])
    out = stitch([empty, _result(["100", "120"])])
    assert out.equity_curve[-1].equity == D(120)


def test_scores_ignore_non_finite_values() -> None:
    m = Metrics(0, 0, 0, math.nan, 0, 0, 0, 0, 0, math.inf, 0, 0, 0, 0, 0)
    fold = Fold(1, T0, T0, T0, T0, {}, math.nan, (SweepRow({}, m),), m)
    res = WalkForwardResult("s", (fold,), _result(["100"]), m, "sharpe")
    assert math.isnan(res.in_sample_score)
    assert math.isnan(res.out_of_sample_score)
