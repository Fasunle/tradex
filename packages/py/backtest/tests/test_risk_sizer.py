import math
from dataclasses import replace
from decimal import Decimal

from tradex_backtest.costs import CostModel
from tradex_backtest.risk_sizer import RiskEngineSizer, _Baselines
from tradex_backtest.simulator import BacktestConfig, Simulator
from tradex_backtest.sizing import SizingInput
from tradex_core.market import AssetClass, InstrumentSpec
from tradex_quant.regime import RISK_ON, Regime, RegimeState
from tradex_quant.strategy import MarketContext, Signal
from tradex_quant.testing import DAY, T0, ScriptedStrategy, close_series, long_signal
from tradex_risk.limits import PRESETS, RiskLevel

D = Decimal
CLOSES = [100 * (1 + 0.01 * math.sin(i)) for i in range(60)]
SERIES = close_series(CLOSES, "BTC/USD", volumes=[1_000_000] * 60)
SPEC = InstrumentSpec(SERIES.ref, "USD", D("0.01"), D("0.0001"), None)
NO_COST = dict.fromkeys(AssetClass, CostModel(D(0), D(0), D(0)))


def request(
    signal: Signal,
    *,
    equity: str = "10000",
    n: int = 40,
    day: int = 39,
    holdings: dict | None = None,  # type: ignore[type-arg]
    regime: RegimeState = RISK_ON,
) -> SizingInput:
    hist = SERIES.head(n)
    return SizingInput(
        signal,
        hist.bars[-1].close,
        D(equity),
        D(equity),
        0,
        regime,
        SPEC,
        as_of=T0 + day * DAY,
        holdings=holdings or {},
        history=hist,
    )


def stop_signal(stop: str = "90") -> Signal:
    return long_signal(SERIES.ref, stop_hint=D(stop))


def test_sizes_through_the_risk_engine_like_paper_and_live() -> None:
    sizer = RiskEngineSizer()
    qty = sizer.size(request(stop_signal()))
    ((ref, decision),) = sizer.decisions
    assert ref == SERIES.ref
    assert decision.approved
    assert qty == decision.quantity
    price = request(stop_signal()).price
    assert qty * price <= D(10000) * PRESETS[RiskLevel.MODERATE].max_crypto
    assert qty == qty.quantize(D("0.0001"))  # rounded down to the lot step


def test_no_stop_means_no_trade() -> None:
    sizer = RiskEngineSizer()
    assert sizer.size(request(long_signal(SERIES.ref))) == 0
    assert "stop_valid" in sizer.decisions[0][1].reason


def test_missing_context_or_empty_account_sizes_zero() -> None:
    sizer = RiskEngineSizer()
    assert sizer.size(replace(request(stop_signal()), as_of=None)) == 0
    assert sizer.size(replace(request(stop_signal()), history=None)) == 0
    assert sizer.size(request(stop_signal(), equity="0")) == 0
    assert sizer.decisions == []


def test_short_history_means_unknown_volatility_and_liquidity() -> None:
    sizer = RiskEngineSizer()
    assert sizer.size(request(stop_signal(), n=10, day=9)) == 0
    names = {c.name for c in sizer.decisions[0][1].failed}
    assert {"volatility_known", "liquidity_known"} <= names


def test_regime_and_holdings_reduce_size() -> None:
    full = RiskEngineSizer().size(request(stop_signal()))
    off = RegimeState(Regime.RISK_OFF, 0.5, ("test",))
    assert RiskEngineSizer().size(request(stop_signal(), regime=off)) < full
    other = replace(SERIES.ref, symbol="ETH/USD")
    held = {other: (D(1), D(900))}  # 9% of a 10% crypto cap already used
    assert RiskEngineSizer().size(request(stop_signal(), holdings=held)) < full


def test_trading_capital_caps_the_risk_base() -> None:
    capped = RiskEngineSizer(trading_capital=D(5000)).size(request(stop_signal()))
    full = RiskEngineSizer().size(request(stop_signal()))
    assert D(0) < capped < full


def test_kill_switch_latches_for_the_rest_of_the_run() -> None:
    sizer = RiskEngineSizer()
    assert sizer.size(request(stop_signal(), equity="10000", day=39)) > 0
    assert sizer.size(request(stop_signal(), equity="8000", day=50)) == 0  # 20% drawdown
    assert sizer.breakers.killed
    assert sizer.size(request(stop_signal(), equity="10000", day=55)) == 0


def test_baselines_roll_by_day_and_iso_week() -> None:
    b = _Baselines()
    assert b.update(T0, D(100)) == (D(100), D(100), D(100))
    assert b.update(T0 + DAY / 2, D(90)) == (D(100), D(100), D(100))
    assert b.update(T0 + DAY, D(95)) == (D(100), D(95), D(100))  # Tuesday: same week
    assert b.update(T0 + 7 * DAY, D(120)) == (D(120), D(120), D(120))  # next Monday


def test_simulator_runs_with_the_risk_sizer() -> None:
    def plan(ctx: MarketContext) -> list[Signal]:
        return [stop_signal("80")] if len(ctx.series[SERIES.ref]) == 30 else []

    sizer = RiskEngineSizer()
    cfg = BacktestConfig(initial_cash=D(10000), costs=NO_COST, specs={SERIES.ref: SPEC})
    res = Simulator(ScriptedStrategy(plan), {SERIES.ref: SERIES}, cfg, sizer).run()
    assert len(res.trades) == 1
    trade = res.trades[0]
    assert trade.quantity * trade.entry_price <= D(1000) * D("1.03")  # 10% cap, next-open drift
    assert sizer.decisions[0][1].approved
