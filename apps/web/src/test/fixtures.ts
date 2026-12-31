import type { components } from "@tradex/api-client";

type S = components["schemas"];

export function portfolio(over: Partial<S["PortfolioOut"]> = {}): S["PortfolioOut"] {
  return {
    mode: "paper",
    as_of: "2026-12-06T12:00:00Z",
    stale: false,
    cash: "9000",
    equity: "10100",
    trading_capital: "10000",
    exposure: "1100",
    pnl_today: "100",
    pnl_total: "-25.5",
    positions: [
      {
        bot_id: "crypto-trend",
        symbol: "BTC/USD",
        venue: "alpaca",
        asset_class: "crypto",
        quantity: "0.0200000000",
        average_price: "50000",
        last_price: "55000",
        unrealized_pnl: "100",
        stop: "48000",
      },
    ],
    breakers: { killed: false, halted: false, reconciliation_halted: false, entries_enabled: true },
    pending_approvals: 2,
    simulated_transfers: false,
    ...over,
  };
}

export function history(over: Partial<S["PortfolioHistoryOut"]> = {}): S["PortfolioHistoryOut"] {
  return {
    range: "3m",
    benchmark_symbol: "SPY",
    points: [
      { at: "2026-12-01T00:00:00Z", equity: "10000.00", growth: "10000.00", benchmark: "10000.00", drawdown: "0.000000" },
      { at: "2026-12-02T00:00:00Z", equity: "10400.00", growth: "10400.00", benchmark: "10100.00", drawdown: "0.000000" },
    ],
    summary: {
      start_equity: "10000.00",
      end_equity: "10400.00",
      return_ex_deposits: "0.040000",
      max_drawdown: "0.012300",
      current_drawdown: "0.000000",
    },
    goal_progress: {
      elapsed_years: "0.1000",
      required_return_to_date: "0.009576",
      actual_return_to_date: "0.040000",
      on_track: true,
      target_value: "13310.00",
      equity: "10400.00",
      current_drawdown: "0.000000",
      max_drawdown: "0.15",
    },
    ...over,
  };
}

export function proposal(over: Partial<S["ProposalOut"]> = {}): S["ProposalOut"] {
  return {
    id: "p1",
    bot_id: "crypto-trend",
    symbol: "ETH/USD",
    venue: "alpaca",
    asset_class: "crypto",
    quantity: "0.5000",
    entry_price: "3000",
    stop: "2800",
    reason: "trend_rotation: momentum rank 1",
    status: "pending",
    decided_by: null,
    detail: "risk gate: approved, reserved $1,500",
    created_at: "2026-12-06T11:00:00Z",
    expires_at: "2026-12-06T12:00:00Z",
    research: {
      report_id: "r1",
      as_of: "2026-12-06T02:00:00Z",
      verdict: "buy",
      conviction: 4,
      thesis: "Short thesis summary.",
    },
    ...over,
  };
}

export function report(over: Partial<S["ReportDetailOut"]> = {}): S["ReportDetailOut"] {
  return {
    id: "r1",
    symbol: "ETH/USD",
    as_of: "2026-12-06T02:00:00Z",
    model: "claude-opus-5-5",
    verdict: "buy",
    conviction: 4,
    horizon_days: 20,
    entry_price: "3000",
    cost_usd: "0.42",
    unverified_sources: 0,
    report: {
      thesis: "The full thesis, longer than the summary.",
      bull_case: "Bull case text.",
      bear_case: "Bear case text.",
      risks: [{ risk: "Regulatory news", severity: "high" }],
      catalysts: [{ event: "ETF decision", date: "2026-12-20", impact: "positive" }],
      red_flags: ["Thin weekend liquidity"],
      invalidation: "Close below 2,700.",
      sources: [
        { title: "Exchange filing", url: "https://example.com/filing", published: "2026-12-05" },
        { title: "Bad link", url: "javascript:alert(1)", published: "2026-12-05" },
      ],
    },
    ...over,
  };
}

export function goals(over: Partial<S["GoalsOut"]> = {}): S["GoalsOut"] {
  return {
    risk_level: "moderate",
    max_drawdown: "0.1875",
    goal: "",
    starting_capital: null,
    monthly_contribution: null,
    target_annual_return: null,
    horizon_years: null,
    stored: false,
    updated_at: null,
    applies_on_engine_restart: true,
    ...over,
  };
}

export function bot(over: Partial<S["BotOut"]> = {}): S["BotOut"] {
  return {
    id: "crypto-trend",
    strategy: "trend_rotation",
    asset_class: "crypto",
    allocation: "2000",
    allocation_currency: "USD",
    max_open_positions: 5,
    autonomy: 1,
    status: "running",
    crashed: null,
    params: { lookback: 20 },
    open_positions: 1,
    allocation_used: "1000",
    unrealized_pnl: "100",
    realized_pnl: "-25.5",
    limits: { stop_loss: "0.0100000000", risk_per_trade: "0.005", daily_loss: "0.02", max_loss: "0.1" },
    losses: { today: "10", today_limit: "40", from_peak: "50", from_peak_limit: "200", halted: false, blocked: null },
    ...over,
  };
}

export function order(over: Partial<S["OrderOut"]> = {}): S["OrderOut"] {
  return {
    client_order_id: "o1",
    bot_id: "crypto-trend",
    symbol: "BTC/USD",
    venue: "alpaca",
    asset_class: "crypto",
    side: "buy",
    role: "entry",
    order_type: "limit",
    quantity: "0.02",
    limit_price: "50100",
    stop_price: null,
    status: "filled",
    filled_quantity: "0.02",
    notional_filled: "1000",
    fees: "1.5",
    fee_quantity: "0",
    detail: "",
    created_at: "2026-12-06T09:00:00Z",
    updated_at: "2026-12-06T09:00:05Z",
    ...over,
  };
}

export function fill(over: Partial<S["FillOut"]> = {}): S["FillOut"] {
  return {
    fill_id: "f1",
    client_order_id: "o1",
    bot_id: "crypto-trend",
    symbol: "BTC/USD",
    side: "buy",
    quantity: "0.02",
    price: "50000",
    fee: "1.5",
    fee_quantity: "0",
    at: "2026-12-06T09:00:05Z",
    ...over,
  };
}

export function botDetail(over: Partial<S["BotDetailOut"]> = {}): S["BotDetailOut"] {
  return {
    ...bot(),
    positions: [{ ...portfolio().positions[0]!, stop_distance: "0.127273", opened_at: "2026-12-06T09:00:05Z", report_id: "r1" }],
    recent_orders: [order()],
    recent_commands: [],
    test_trade: null,
    last_check: null,
    ...over,
  };
}

export function analytics(over: Partial<S["BotAnalyticsOut"]> = {}): S["BotAnalyticsOut"] {
  return {
    bot_id: "crypto-trend",
    trades: 4,
    wins: 3,
    win_rate: "0.75",
    realized_pnl: "-25.5",
    fees: "6",
    gross_profit: "30",
    gross_loss: "55.5",
    profit_factor: "0.5405",
    max_drawdown: "60",
    ...over,
  };
}

export function account(over: Partial<S["CapitalAccountOut"]> = {}): S["CapitalAccountOut"] {
  return {
    venue: "alpaca",
    currency: "USD",
    trading_capital: "10050",
    vault: "250",
    paid_out: "500",
    net_deposits: "10000",
    realized_pnl: "800",
    ...over,
  };
}

export function capital(over: Partial<S["CapitalOut"]> = {}): S["CapitalOut"] {
  return { accounts: [account()], totals: [account({ venue: "all" })], ...over };
}

export function ledgerEntry(over: Partial<S["LedgerEntryOut"]> = {}): S["LedgerEntryOut"] {
  return {
    id: 7,
    group_id: "g1",
    entry_type: "sweep",
    bucket: "vault",
    venue: "alpaca",
    amount: "125",
    currency: "USD",
    reference: "50% of realized P&L",
    approved_by: null,
    occurred_at: "2026-12-05T21:00:00Z",
    ...over,
  };
}

export function transfer(over: Partial<S["TransferOut"]> = {}): S["TransferOut"] {
  return { id: 1, venue: "alpaca", amount: "10000", currency: "USD", detected_at: "2026-12-01T10:00:00Z", note: "deposit", ...over };
}

export function reportSummary(over: Partial<S["ReportOut"]> = {}): S["ReportOut"] {
  return {
    id: "r1",
    symbol: "BTC/USD",
    as_of: "2026-12-05T02:00:00Z",
    model: "claude-opus-5-5",
    verdict: "buy",
    conviction: 4,
    horizon_days: 20,
    entry_price: "50000",
    cost_usd: "0.42",
    unverified_sources: 0,
    ...over,
  };
}

export function scorecard(over: Partial<S["ScorecardOut"]> = {}): S["ScorecardOut"] {
  return {
    as_of: "2026-12-05T21:00:00Z",
    reports: 12,
    benchmark: "SPY",
    horizons: [5, 20, 60],
    rows: [
      {
        verdict: "buy",
        conviction: 4,
        reports: 6,
        hit_rate: { "5": 0.5, "20": 0.6666, "60": null },
        avg_excess: { "5": 0.004, "20": -0.012, "60": null },
        scored: { "5": 6, "20": 3, "60": 0 },
      },
    ],
    ...over,
  };
}

export function auditEntry(over: Partial<S["AuditEntryOut"]> = {}): S["AuditEntryOut"] {
  return {
    id: 42,
    occurred_at: "2026-12-06T10:00:00Z",
    actor: "me",
    action: "command.halt",
    payload: { reason: "news" },
    hash: "abcdef0123456789",
    ...over,
  };
}

export function botHealth(over: Partial<S["BotHealthOut"]> = {}): S["BotHealthOut"] {
  return {
    bot_id: "crypto-trend",
    strategy: "trend_rotation",
    asset_class: "crypto",
    status: "green",
    action: "Keep running.",
    reason: "in line with the backtest: +3.0% over 30 days",
    days: 30,
    live_return: "0.030000",
    live_drawdown: "0.010000",
    z: "0.200000",
    p2_5: "-0.080000",
    p10: "-0.040000",
    p50: "0.025000",
    p95_max_drawdown: "0.120000",
    backtest_ran_at: "2026-12-05T10:00:00Z",
    ...over,
  };
}

export function botScore(over: Partial<S["BotScoreOut"]> = {}): S["BotScoreOut"] {
  return {
    bot_id: "crypto-trend",
    strategy: "trend_rotation",
    asset_class: "crypto",
    score: { total: 82, risk_return: "36.0", drawdown: "16.0", trade_quality: "12.0", reliability: "18.0" },
    advice: "raise",
    reason: "+6.0% over 40 days and 31 closed trades, in line with its backtest.",
    allocation: "100",
    suggested_allocation: "150.00",
    days: 40,
    trades: 31,
    realized_pnl: "6.5",
    total_return: "0.060000",
    max_drawdown: "0.030000",
    ...over,
  };
}

export function strategyScore(over: Partial<S["StrategyScoreOut"]> = {}): S["StrategyScoreOut"] {
  return {
    strategy: "trend_rotation",
    rating: "good",
    score: 75,
    backtest: { total: 75, risk_return: "32.0", drawdown: "10.0", trade_quality: "14.0", reliability: "19.0" },
    backtest_ran_at: "2026-12-05T10:00:00Z",
    live: null,
    bots: 1,
    trades: 4,
    realized_pnl: "6.5",
    ...over,
  };
}

export function scores(over: Partial<S["ScoresOut"]> = {}): S["ScoresOut"] {
  return { bots: [botScore()], strategies: [strategyScore()], ...over };
}

export function journalTrade(over: Partial<S["JournalTradeOut"]> = {}): S["JournalTradeOut"] {
  return {
    bot_id: "crypto-trend",
    strategy: "pullback_mr",
    symbol: "BTC/USD",
    result: "won",
    opened_at: "2026-12-05T10:00:00Z",
    closed_at: "2026-12-07T11:00:00Z",
    quantity: "0.002",
    average_cost: "50000",
    exit_price: "52000",
    pnl: "3.5",
    pnl_pct: "0.035000",
    r_multiple: "3.50",
    hold_hours: "49.00",
    entry_reason: "RSI(2) 4.0 in uptrend",
    exit_reason: "reverted",
    params: { entry_rsi: 10 },
    regime: "risk_on",
    facts: { rsi_2: 4, return_60: 0.12, above_sma_200: null },
    ...over,
  };
}

export function missedTrade(over: Partial<S["MissedTradeOut"]> = {}): S["MissedTradeOut"] {
  return {
    at: "2026-12-06T08:00:00Z",
    bot_id: "crypto-trend",
    strategy: "pullback_mr",
    symbol: "ETH/USD",
    price: "3000",
    reason: "RSI(2) 6.0 in uptrend",
    outcome: "expired",
    detail: "nobody approved it in time",
    params: {},
    regime: "risk_on",
    facts: {},
    ...over,
  };
}

export function journal(over: Partial<S["JournalOut"]> = {}): S["JournalOut"] {
  return {
    won: 1,
    lost: 1,
    even: 0,
    pnl: "1.5",
    missed_total: 1,
    trades: [
      journalTrade(),
      journalTrade({ bot_id: "eq-1", result: "lost", pnl: "-2", pnl_pct: "-0.020000", r_multiple: "-1.00", exit_reason: "stop loss" }),
    ],
    missed: [missedTrade()],
    comparison: [],
    comparison_needs: 10,
    ...over,
  };
}

export function health(over: Partial<S["PortfolioHealthOut"]> = {}): S["PortfolioHealthOut"] {
  return {
    as_of: "2026-12-06T12:00:00Z",
    bots: [botHealth()],
    markets: [{ asset_class: "crypto", status: "green", bots: 1 }],
    current_drawdown: "0.05",
    cut_drawdown: "0.1",
    kill_drawdown: "0.15",
    daily_pnl: "-120",
    daily_loss_limit: "480",
    ...over,
  };
}

export function backtestSummary(over: Partial<S["BacktestSummaryOut"]> = {}): S["BacktestSummaryOut"] {
  return {
    strategy: "trend_rotation",
    ran_at: "2026-12-05T10:00:00Z",
    risk_level: null,
    sizing: "equal weight, 5",
    start: "2024-01-01T00:00:00Z",
    end: "2026-12-01T00:00:00Z",
    folds: 2,
    metrics: { total_return: "0.234500", sharpe: "1.234000", max_drawdown: "-0.120000", trades: "42", profit_factor: null },
    ...over,
  };
}

export function backtest(over: Partial<S["BacktestOut"]> = {}): S["BacktestOut"] {
  return {
    ...backtestSummary(),
    objective: "sharpe",
    in_sample_score: "1.500000",
    out_of_sample_score: null,
    equity: [
      { at: "2024-01-01T00:00:00Z", equity: "10000" },
      { at: "2024-01-02T00:00:00Z", equity: "10100.5" },
    ],
    fold_results: [
      {
        index: 1,
        train_start: "2022-01-01T00:00:00Z",
        train_end: "2023-12-31T00:00:00Z",
        test_start: "2024-01-01T00:00:00Z",
        test_end: "2024-06-30T00:00:00Z",
        params: { top_n: 2, trend_ma: 150 },
        train_score: "1.100000",
        test: { total_return: "0.050000", sharpe: "0.900000", max_drawdown: "-0.060000" },
      },
    ],
    param_stability: { top_n: [{ value: 2, count: 1 }] },
    ...over,
  };
}

export function metrics(over: Partial<S["AnalyticsOut"]> = {}): S["AnalyticsOut"] {
  return {
    range: "all",
    bot: null,
    market: null,
    trades: {
      trades: 3,
      wins: 2,
      losses: 1,
      win_rate: "0.666667",
      realized_pnl: "14",
      gross_profit: "26",
      gross_loss: "12",
      profit_factor: "2.166667",
      average_win: "13",
      average_loss: "-12",
      expectancy: "4.666666",
      average_hold_hours: "1.00",
      fees: "3",
      costs_share: "0.176471",
      slippage_bps: "-16.50",
      slippage_fills: 6,
    },
    returns: { days: 25, total_return: "0.025000", volatility: "0.120000", sharpe: "1.800000", max_drawdown: "0.010000" },
    by_bot: [
      { key: "a", pnl: "6", trades: 2 },
      { key: "b", pnl: "8", trades: 1 },
    ],
    by_strategy: [{ key: "trend_rotation", pnl: "14", trades: 3 }],
    by_symbol: [{ key: "BTC/USD", pnl: "14", trades: 3 }],
    by_market: [{ key: "crypto", pnl: "14", trades: 3 }],
    monthly: [
      { month: "2026-10", ret: "0.150000" },
      { month: "2026-11", ret: "-0.020000" },
    ],
    rolling_sharpe: [{ day: "2026-11-30", value: "1.200000" }],
    exposure: [{ market: "crypto", value: "150", share: "1.000000" }],
    correlation: { bots: ["a", "b"], matrix: [["1.000000", "0.250000"], ["0.250000", null]] },
    ...over,
  };
}
