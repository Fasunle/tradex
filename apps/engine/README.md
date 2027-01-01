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
- `walkforward`: rolling folds (`--train-days 730 --test-days 182` from `--since 2022-01-01`), small built-in grid per strategy, `--objective sharpe`, `--min-trades`; the report has OOS metrics, folds, parameter stability and a robustness heatmap. It also stores the stitched out-of-sample returns as the `strategy_returns` snapshot, which the dashboard's goal-feasibility check resamples (spec 011 D3; the last run wins).
- `factors`: rank IC of each factor (and the composite) vs `--horizon`-day forward returns every `--step` days; `--benchmark` feeds relative strength and is left out of the cross-section.
- `--risk-level conservative|moderate|aggressive` sizes through the risk engine (same checks and limits as paper/live) instead of equal weight.
- Backtests and walk-forwards apply a new bot's loss limits (spec 015). Change them with `--stop-loss 0.02 --risk-per-trade 0.005 --daily-loss 0.02 --max-loss 0.1`, or use only the strategy's stops with `--no-loss-limits`. Results from before 2026-12-31 had none, so they aren't comparable.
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
- `TRADEX_COIN_FEES_ENABLED` (spec 020): book the fees Alpaca takes in the coin. Unset means on in paper and off in live. While it is off no crypto is bought, because its stop would be refused.
- Refuses a key that can withdraw (and, in live mode, one whose permissions can't be confirmed). Exit 0 OK, 1 refused/unreachable, 2 missing keys or live not fully enabled.
- Orders, fills and detected transfers are stored in Postgres (`pnpm db:migrate` first; migration 0005). The OMS reloads open orders on restart and re-queries the broker before doing anything else.

## Engine (paper, scheduled)

```bash
pnpm engine --benchmark SPY [--risk-level moderate]   # blocks; Ctrl-C to stop
```

- Start-up: broker key check (refuses withdrawal-capable keys), OMS sync, pending approvals expired (`restart`), reconciliation, then the scheduler.
- **First start (spec 014):** with an empty ledger, no fills and no positions, reconciliation books the broker's cash to the vault as the opening balance, once. Bots can trade after you move some to trading on `/capital`.
- Jobs (APScheduler, times US/Eastern, `max_instances=1`, `coalesce`): crypto cycle every 4 h; equities cycle 09:35 Mon–Fri; OMS sync every minute; a running test trade every 10 s; reconciliation every 5 min; approval expiry every minute; research nightly 19:00 (the sidecar, ADR 0003); daily summary 16:15 Mon–Fri. A failing job emits `job_failed` and the others keep running.
- Bots come from the `bots` table (halted bots are skipped; autonomy 0/1/2 = L0/L1/L2). Each trades the stored instruments of its asset classes that have trading rules.
- Prices: Alpaca latest trade; if the feed fails, the last stored close (the risk engine's freshness check then decides).
- Events go to the log and the Redis stream `tradex:events` (capped). Redis down → logged once as `event_stream_down`; trading continues.
- Pending approvals are stored in `proposals` (migration 0006). You approve or reject them from the dashboard (API commands, below).
- **Dashboard commands (spec 010):** the `process_commands` job (every 2 s) claims rows from `engine_commands` and runs them in `CommandProcessor` through the same code as everything else: approval queue, risk gate, OMS (flatten = cancel the bots' orders, then banded exits), capital book (cap raise / vault unlock need the API's re-auth flag). Commands that raise risk are refused here too unless the API marked them re-authenticated. Each result is stored on the row, audited (hash chain) and emitted as `command_done` / `command_failed`. A command older than 5 min expires unrun.
- **Deleting a bot (spec 013):** `delete_bot` is refused unless the bot is paused or halted and has no position, working order or pending proposal. It then leaves the risk gate (allocation freed), the supervisor and the scheduler. The row is archived as `deleted` (its orders, P&L and marks keep its name, so the name stays taken) or removed outright if nothing refers to it (no orders, proposals or ledger rows, and only $0 daily marks). `load_bots` skips deleted bots.
- **Loss limits (spec 015):** after every order sync `LossGuard` checks each bot. At its daily or maximum loss it rejects waiting proposals, cancels entries and sells everything; after the maximum loss the bot needs a resume with a reason. It also sells a position stuck below its stop and replaces a stop that lapsed. Needs migration 0010 (`pnpm db:migrate`).
- **Run now (spec 016):** `run_bot` runs one bot's normal cycle at once and returns a reason per instrument and the date of the newest daily price. Refused if the bot is stopped, a check is already running, or US stocks are closed. The engine does not refresh prices itself: run `pnpm backfill` daily.
- **Test trade (spec 016, `paper_test.py`):** `test_trade` buys about $20 of a coin no bot holds, after your approval, waits for the stop loss, then sells. Paper mode only. Its orders belong to the reserved bot `test:trade`, which is in the risk gate only during the test. The `advance_test_trade` job moves it along every 10 s while one is active; its state is the `paper_test` snapshot, so a restart carries on.
- **Halt and flatten** also reject waiting proposals, and an approval is refused while trading is halted.
- **State for the API:** `publish_state` (every minute and after commands) writes the `state` snapshot (cash, equity, positions with stops and unrealized P&L, breakers, bots, pending count). It also records an `equity_points` row (migration 0008): at most one every 5 minutes, the last point of each day kept forever, intraday points pruned after 30 days. These feed the dashboard's equity chart, drawdown and goal progress (spec 011 D4). The nightly research run and `pnpm scorecard` write the `scorecard` snapshot. Every event about a bot carries `bot_id`.
- **Spec 012:** `publish_state` also upserts each bot's daily mark (`bot_daily_marks`, migration 0009: allocation and unrealized P&L, one row per bot and UTC day) for the health statuses, publishes the risk limits, the strategy list and `simulated_transfers` (true only in paper mode on the simulated broker: `pnpm engine` runs Alpaca paper, whose cash only Alpaca can change), and emits `state_published` so open dashboard pages refresh. `pnpm walkforward` stores the run per strategy as `walkforward:<strategy>` (OOS returns and equity, metrics, folds, parameter stability) for the backtest viewer and the health bands, as well as `strategy_returns` (the latest run of any strategy) for the goal wizard.
- Without `--risk-level`, the engine uses your stored goals (`PUT /goals`), turned into a profile within the hard caps; with no goals, `moderate`.
- Known limits: the equities cron does not know market holidays (the cycle then finds no new bar and the price band/freshness checks hold); sweep high-water marks are not persisted yet.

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
| `src/tradex_engine/orchestration_store.py` | `SqlApprovalStore`, stored report → `ReportView`, `load_bots` |
| `src/tradex_engine/market_view.py` | `StoreMarketView` (bars, live price with fallback, regime, portfolio marks) |
| `src/tradex_engine/events.py` | Log sink, Redis stream sink (degrades when Redis is down), fan-out |
| `src/tradex_engine/scheduler.py` | Job table and registration (no overlap, failures reported) |
| `src/tradex_engine/runtime.py` | `build_runtime`: gate, OMS, queue, cycle, reconciler, supervisor wired over the DB |
| `src/tradex_engine/engine_cli.py` | `run` subcommand (`pnpm engine`) |
| `src/tradex_engine/commands.py` | `CommandProcessor`: dashboard commands → queue / gate / OMS / capital book |
| `src/tradex_engine/testing.py` | Shared test rig (SQLite DB, seeded bot, simulated broker, runtime) |
| `tests/` | CLI wiring tests with fake providers on in-memory SQLite |
