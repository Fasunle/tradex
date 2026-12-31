from collections.abc import Callable

import pytest

RunCli = Callable[[list[str]], tuple[int, str]]
BT = ["backtest", "--since", "2024-09-01", "--benchmark", "BTC/USD"]


@pytest.mark.parametrize("strategy", ["trend_rotation", "pullback_mr"])
def test_backtest_runs_on_stored_bars(run: RunCli, strategy: str) -> None:
    code, text = run([*BT, "--strategy", strategy, "--max-positions", "2"])
    assert code == 0, text
    assert f"strategy {strategy}" in text
    assert "max drawdown" in text
    assert "assumption: alpaca:ETH/USD" in text  # no stored rules -> backtest default, reported
    assert "assumption: alpaca:BTC/USD" not in text


def test_backtest_symbol_filter_and_errors(run: RunCli) -> None:
    code, text = run(
        [
            "backtest",
            "--strategy",
            "trend_rotation",
            "--symbols",
            "eth/usd",
            "--benchmark",
            "BTC/USD",
        ]
    )
    assert code == 0, text
    code, text = run(["backtest", "--strategy", "trend_rotation", "--symbols", "NOPE"])
    assert code == 2
    assert "no stored bars" in text


def test_backtest_without_bars_for_timeframe_is_a_clean_error(run: RunCli) -> None:
    code, text = run(["backtest", "--strategy", "pullback_mr", "--timeframe", "1h"])
    assert code == 2
    assert "no stored bars" in text


def test_backtest_with_the_risk_engine_sizer(run: RunCli) -> None:
    code, text = run([*BT, "--strategy", "trend_rotation", "--risk-level", "conservative"])
    assert code == 0, text
    assert "strategy trend_rotation" in text
    with pytest.raises(SystemExit, match="2"):
        run(["backtest", "--strategy", "trend_rotation", "--risk-level", "yolo"])


def test_backtest_applies_loss_limits_unless_told_not_to(run: RunCli) -> None:
    base = [*BT, "--strategy", "trend_rotation"]
    code, limited = run(base)
    assert code == 0
    code, own_stops = run([*base, "--no-loss-limits"])
    assert code == 0
    assert limited != own_stops
    code, text = run([*base, "--stop-loss", "0.2"])
    assert code == 2
    assert "stop_loss must be above 0 and at most 0.10" in text
