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
