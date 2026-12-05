# Day 5 — Walk-forward validation & factor study (2026-12-05)

Spec: [005](../specs/005-walk-forward-validation.md) · Branch: `feat/day-05-walk-forward` (stacked on Day 4)

## Done
- **Walk-forward runner** (`tradex_backtest.walkforward`): rolling folds (train 730 days / test 182), grid search on each train window by an objective (Sharpe by default, optional minimum trades), judged on the next unseen window; test windows stitched into one out-of-sample equity curve; in-sample vs out-of-sample score; parameter stability.
- **Robustness heatmaps** (`tradex_backtest.robustness`): train score averaged over folds and the other parameters, share of positive cells, best cell vs its neighbours (plateau or spike).
- **Factor study** (`tradex_quant.analysis`): Spearman rank IC per evaluation date for each factor and the composite, mean IC, t-stat, hit rate, top-minus-bottom quantile spread.
- CLI: `pnpm walkforward --strategy …` and `pnpm factors` (both with `--out report.md`); `backtest_job` split into reusable loaders.
- Bug fix (regression test first): a Windows console (cp1252) that can't print `→` crashed after the work was done and lost the report. Output now replaces unprintable characters, and `--out` is written first in UTF-8.

## Results (real data)
Universe: 20 Alpaca crypto USD pairs (the 3 trading pairs + 17 research-only pairs backfilled for the cross-section), daily bars, 2022-01 → 2026-12, $10k, BTC/USD regime filter. 6 folds.

| Run | OOS return | CAGR | Sharpe | Max DD | Trades | Costs | IS → OOS Sharpe |
|---|---|---|---|---|---|---|---|
| Trend rotation, equal weight (5) | −33.2% | −12.9% | −0.49 | −39.0% | 78 | $620 | −0.28 → −0.94 |
| Pullback mean reversion, equal weight (5) | −22.9% | −8.5% | −0.45 | −33.7% | 210 | $1,587 | −0.10 → −0.38 |
| Trend rotation, risk engine (Moderate) | −4.7% | −1.6% | −0.98 | −4.9% | 38 | $50 | −0.42 → −1.50 |

- Robustness: train Sharpe is negative in **100%** of the trend-rotation cells (both sizings). There's no plateau to choose from: every parameter set loses.
- Pullback MR settles on the same parameters (entry RSI 5, exit 70, 10 bars) in later folds, but its test windows still lose more than they make, and costs eat ~16% of capital over the period.
- The risk engine doesn't create an edge. It turns a −39% drawdown into −5% by keeping crypto at 10% of capital.

Factor study (19 coins, BTC benchmark, 21-day horizon): volume IC +0.024 (t 0.84), composite +0.001, momentum −0.007, **trend −0.066 (t −1.97)**. At 7 days, trend is −0.041 (t −2.12). No factor has a usable positive IC on crypto; trend is mildly *contrarian* over the short term.

## Checkpoint: go / no-go
**No-go on both strategies for crypto as they stand.** Paper trading can still start on Day 14 (it costs nothing and tests the plumbing), but:
1. No strategy gets live money on these results. The promotion gates (doc 04 §5) stay as they are.
2. Equities (the main v1 market) aren't tested yet: they need Alpaca keys for stock bars. Re-run `pnpm walkforward` and `pnpm factors` on the S&P/ETF universe as soon as the keys are in. Trend and momentum have much better published evidence on equities than on a 20-coin crypto cross-section.
3. Don't tune weights on these numbers (that's fitting noise). Keep the doc 05 starting weights; the scorecard (Day 7) and the equity re-run decide.
4. For crypto: keep the risk-engine sizing (10% crypto cap) and treat it as an experiment.

## Quality
511 Python tests, coverage 99.98%, per-path gates OK, integration 6/6; ruff, mypy strict, import-linter (9 contracts) clean; TS 24/24.

## Refactor step
Shared `engine` and `run` fixtures in `apps/engine/tests/conftest.py`; `backtest_job` loaders reused by the validation jobs; the factor study slices the benchmark once per date instead of once per instrument.

## Next
Day 6: Claude research agent (tools, prompts, `ResearchReport`, spend cap, caching), with mocks until the Anthropic auth is set up.
