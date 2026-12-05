# 005 — Walk-forward validation, robustness and factor study

Status: implemented 2026-12-05 · Owner: Claude · Date: 2026-12-05 · Money path: no (research tooling; no orders, no money movements)

## Goal
Day 5 of doc 06: judge strategies only on data they weren't tuned on, see whether good parameters form a plateau or a lucky spike, and measure which factors actually predict forward returns (doc 05 §2: weights are validated, not hand-tuned).

## Acceptance criteria
- [x] **Walk-forward runner** (`tradex_backtest.walkforward`): rolling folds (train window → next test window, stepping by the test length). In each fold every grid combination is backtested on the train window; the best by the objective (default Sharpe, optional minimum trade count) runs on the following test window. Test results are stitched into one out-of-sample equity curve and metrics. Bars before a window are indicator warm-up only.
- [x] **Out-of-sample report:** per fold (dates, chosen parameters, train score, test return/Sharpe/drawdown/trades), stitched OOS metrics (return, CAGR, Sharpe, max drawdown, turnover, costs), in-sample vs out-of-sample objective (the overfitting gap), parameter stability (how often each choice won).
- [x] **Robustness heatmaps:** objective averaged over all folds' train sweeps for two chosen parameters (others averaged), with the share of positive cells and the best cell's neighbour ratio (plateau ≈ 1, spike ≪ 1).
- [x] **Factor study** (`tradex_quant.analysis`): every `step` days, each factor's cross-sectional Spearman rank IC against the next `horizon` days' return; mean IC, t-stat, hit rate, and top-minus-bottom quantile spread. Composite score included. Dates with fewer than 3 valid instruments are skipped.
- [x] **CLI:** `pnpm walkforward --strategy … [--risk-level …] [--out report.md]` and `pnpm factors [--horizon 21] [--out …]`, markdown output.
- [x] Coverage ≥ 80% (packages at ~100%), no lookahead (tests check folds never see test data while choosing parameters).

## Design
- Same simulator and strategies as Day 3/4; the sizer is built fresh per run (a risk-engine sizer carries breaker state).
- Stitching chains fold equity: each fold starts from the previous fold's final equity (scaled), so OOS metrics read like one continuous account. Positions are closed at each fold's end (slightly pessimistic: extra costs).
- Statistics are floats (ADR 0002). Nothing here touches money paths.

## Out of scope
Combinatorial purged cross-validation, deflated Sharpe, Monte Carlo of the OOS curve (the risk package's feasibility check covers goal Monte Carlo).

## Results (2026-12-05)
20 crypto pairs, 2022→2026, 6 folds: trend rotation −33% OOS (equal weight) / −4.7% (risk engine, moderate); pullback MR −23%. Train Sharpe is negative across the whole trend grid. No factor shows a usable positive IC on crypto. Checkpoint verdict: no-go for both strategies on crypto; re-run on equities when Alpaca keys are available. Details: [progress/day-05](../progress/day-05.md).
