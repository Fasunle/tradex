# tradex-engine

The engine app: jobs and the `tradex-engine` CLI. It wires the data layer (`tradex-data`) to storage (`tradex-db`). It also builds the execution side (broker, order store, capital ledger) from settings.

## Commands

```bash
# Backfill/update daily bars for the whole universe (packaged universe.yaml)
pnpm backfill

# Options
pnpm backfill --timeframe 1h --since 2024-01-01
pnpm backfill --symbols BTC/USD ETH/USD
pnpm backfill --universe path/to/universe.yaml
```

`pnpm backfill` runs `uv run python -m tradex_engine.cli backfill`. The installed `tradex-engine` command does the same, but some Windows Application Control policies block the generated `.exe` launcher.

- The first run downloads from `--since` (default 2018-01-01). Later runs are incremental, with a 5-bar overlap. If the vendor re-adjusted history (a split or dividend), the full history for that instrument is downloaded again.
- Data QA runs before storage. Bad bars are rejected and listed in the report.
- Exit code 0 means every instrument succeeded, 1 means at least one failed (the others are still stored), 2 means bad arguments.
- Stocks need Alpaca keys (`TRADEX_ALPACA_API_KEY_ID` / `TRADEX_ALPACA_API_SECRET_KEY`, paper keys are fine). Without them each stock fails in the report with a clear message. Crypto bars (Alpaca) need no keys; without keys the report shows a `no_trading_rules` warning and the instrument stays untradable.
- The database comes from `TRADEX_DATABASE_URL` (run `pnpm dev:infra` and `pnpm db:migrate` first).

## Backtests

```bash
pnpm backtest --strategy trend_rotation --since 2022-01-01 --benchmark BTC/USD --max-positions 3
pnpm backtest --strategy pullback_mr --symbols BTC/USD ETH/USD
pnpm backtest --strategy trend_rotation --since 2022-01-01 --benchmark BTC/USD --risk-level moderate
pnpm walkforward --strategy trend_rotation --benchmark BTC/USD [--risk-level moderate] [--out wf.md]
pnpm factors --benchmark BTC/USD [--horizon 21] [--step 21] [--out factors.md]
```

- Runs a strategy (`trend_rotation`, `pullback_mr`) over the stored bars. History before `--since` is indicator warm-up; metrics cover `--since` onwards.
- `walkforward`: rolling folds (`--train-days 730 --test-days 182` from `--since 2022-01-01`), small built-in grid per strategy, `--objective sharpe`, `--min-trades`; the report has OOS metrics, folds, parameter stability and a robustness heatmap.
- `factors`: rank IC of each factor (and the composite) vs `--horizon`-day forward returns every `--step` days; `--benchmark` feeds relative strength and is left out of the cross-section.
- `--risk-level conservative|moderate|aggressive` sizes through the risk engine (same checks and limits as paper/live) instead of equal weight.
- `--benchmark` turns on the regime filter (exposure halves in risk-off). Instruments without stored trading rules use backtest defaults, listed as `assumption:` lines.
- `pnpm backfill --since 2021-01-01 --full` re-downloads history from `--since` (to extend it backwards).

## Research (Claude)

```bash
ant auth login          # or set ANTHROPIC_API_KEY; Tradex never reads the key itself
pnpm research AAPL --benchmark SPY [--no-web] [--out aapl.md]
```

- One deep dive with Claude Opus 5.5 over the stored bars and factor ranks, plus Alpaca news (with keys), SEC filings (with `TRADEX_SEC_USER_AGENT`) and web search/fetch (`--no-web` turns them off). Prints the report: verdict, conviction, bull and bear case, invalidation, catalysts, risks, sources, cost.
- `pnpm research:nightly --benchmark SPY [--shortlist 20] [--deep-dives 5] [--no-news] [--no-web]`: quant screen → news tagging batch (Claude Haiku 5.5, needs Alpaca news) → deep dives on the best few (skipping assets already researched today) → ranked watchlist. Risk-off halves the shortlist.
- `pnpm scorecard --benchmark SPY [--days 180]`: hit rate and average excess return of stored reports by verdict and conviction at 5/20/60 trading days.
- Reports are stored in `research_reports` (`pnpm db:migrate` first).
- Spend cap: `TRADEX_RESEARCH_MONTHLY_BUDGET_USD` (150) enforced per day; every request is logged to `var/claude-spend.jsonl`. Exit code 1 when no report was produced (refusal, budget, invalid output).

## Execution (paper)

```bash
pnpm broker-check        # paper keys: trade permission, no withdrawal, account cash/equity
```

- Builds the Alpaca broker from `TRADEX_ALPACA_API_KEY_ID` / `TRADEX_ALPACA_API_SECRET_KEY`. **Always the paper endpoint** unless all three live switches are on: `TRADEX_TRADING_MODE=live`, `TRADEX_LIVE_TRADING_CONFIRMED=true`, `TRADEX_EXECUTION_LIVE_ENABLED=true`. You'll be asked before any of them is switched on.
- Refuses a key that can withdraw (and, in live mode, one whose permissions can't be confirmed). Exit 0 OK, 1 refused/unreachable, 2 missing keys or live not fully enabled.
- Orders, fills and detected transfers are stored in Postgres (`pnpm db:migrate` first; migration 0005). The OMS reloads open orders on restart and re-queries the broker before doing anything else.

## Layout

| File | Purpose |
|---|---|
| `src/tradex_engine/cli.py` | Argument parsing and wiring (settings → providers → ingestor → store) |
| `src/tradex_engine/backfill.py` | Provider construction per venue, report formatting |
| `src/tradex_engine/backtest_job.py` | Stored bars → simulator → metrics report |
| `src/tradex_engine/validation_job.py` | Walk-forward report (grids per strategy, heatmap axes) and factor study, as markdown |
| `src/tradex_engine/research_data.py` | `ResearchData` for the agent: stored bars, factor ranks, levels, regime, news, filings |
| `src/tradex_engine/research_job.py` | Builders for the research data, budget and agent; report formatting |
| `src/tradex_engine/research_pipeline_job.py` | DB report store, news feed, nightly watchlist and scorecard formatting |
| `src/tradex_engine/research_cli.py` | `research`, `research-nightly`, `scorecard` subcommands |
| `src/tradex_engine/execution_store.py` | `SqlOrderStore` (orders + fills), `SqlLedgerStore` (capital ledger append + rebuild), `SqlTransferLog` |
| `src/tradex_engine/execution_wiring.py` | `build_broker` (paper unless all live switches are on), `broker_check`, `TransferRecorder` |
| `tests/` | CLI wiring tests with fake providers on in-memory SQLite |
