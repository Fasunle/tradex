import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { bot, metrics } from "@/test/fixtures";

import { MetricsFromSearch, MetricsSection, parseFilters } from "./analytics-sections";
import {
  AnalyticsFilterForm,
  Attribution,
  CorrelationTable,
  ExecutionGrid,
  ExposureBars,
  heatColor,
  MonthlyHeatmap,
  ReturnsGrid,
  RollingSharpe,
  TradeQualityGrid,
} from "./metrics";

const chart = vi.hoisted(() => {
  const setData = vi.fn();
  const remove = vi.fn();
  const createChart = vi.fn(() => ({ addSeries: () => ({ setData }), remove, timeScale: () => ({ fitContent: vi.fn() }) }));
  return { setData, remove, createChart };
});
vi.mock("lightweight-charts", () => ({ createChart: chart.createChart, LineSeries: "Line" }));

const ok = <T,>(data: T) => async () => ({ ok: true as const, data });
const fail = (detail: string) => async () => ({ ok: false as const, status: 500, detail });
const empty = metrics({
  trades: { ...metrics().trades, trades: 0, wins: 0, losses: 0, slippage_bps: null, slippage_fills: 0 },
  returns: { days: 0, total_return: null, volatility: null, sharpe: null, max_drawdown: null },
  monthly: [],
  rolling_sharpe: [],
  exposure: [],
  correlation: null,
});

describe("metric grids", () => {
  it("show returns, trade quality and execution", () => {
    const m = metrics();
    render(
      <>
        <ReturnsGrid report={m} />
        <TradeQualityGrid report={m} />
        <ExecutionGrid report={m} />
      </>,
    );
    expect(screen.getByText("+2.5%")).toHaveClass("text-emerald-400");
    expect(screen.getByText("1.80")).toBeInTheDocument(); // Sharpe
    expect(screen.getByText("3 (2 won, 1 lost)")).toBeInTheDocument();
    expect(screen.getByText("67%")).toBeInTheDocument();
    expect(screen.getByText("2.17")).toBeInTheDocument(); // profit factor
    expect(screen.getByText("1.0 h")).toBeInTheDocument();
    expect(screen.getByText("-16.50 bps")).toHaveClass("text-emerald-400"); // better than the limit
    expect(screen.getByText("17.6%")).toBeInTheDocument();
  });

  it("say what's missing when there's no data", () => {
    render(
      <>
        <ReturnsGrid report={empty} />
        <TradeQualityGrid report={empty} />
        <ExecutionGrid report={empty} />
        <Attribution report={empty} />
        <MonthlyHeatmap months={[]} />
        <RollingSharpe points={[]} />
        <ExposureBars exposure={[]} />
        <CorrelationTable correlation={null} />
      </>,
    );
    expect(screen.getByText(/Needs daily marks from a running bot: they start/)).toBeInTheDocument();
    expect(screen.getByText("No closed trades in this range.")).toBeInTheDocument();
    expect(screen.getByText("Nothing to attribute yet.")).toBeInTheDocument();
    expect(screen.getByText("Needs 30 days of a running bot.")).toBeInTheDocument();
    expect(screen.getByText("No open positions.")).toBeInTheDocument();
    expect(screen.getByText(/two bots with 20 days/)).toBeInTheDocument();
  });

  it("colour slippage worse than the limit red and odd values as gaps", () => {
    const m = metrics({ trades: { ...metrics().trades, slippage_bps: "4.00", average_hold_hours: null, profit_factor: null } });
    render(<ExecutionGrid report={m} />);
    expect(screen.getByText("4.00 bps")).toHaveClass("text-red-400");
    render(<TradeQualityGrid report={m} />);
    expect(screen.getAllByText("—").length).toBe(2);
  });
});

describe("charts and tables", () => {
  it("attribution per bot, strategy, symbol and market", () => {
    render(<Attribution report={metrics()} />);
    const byBot = screen.getByRole("table", { name: "P&L by bot" });
    expect(within(byBot).getByText("+$8.00")).toHaveClass("text-emerald-400");
    expect(within(screen.getByRole("table", { name: "P&L by market" })).getByText("Crypto")).toBeInTheDocument();
  });

  it("monthly heatmap: a row per year, coloured cells", () => {
    render(<MonthlyHeatmap months={metrics().monthly} />);
    const cell = screen.getByText("+15.0%");
    expect(cell).toHaveStyle({ backgroundColor: heatColor("0.15") });
    expect(screen.getByText("-2.0%")).toBeInTheDocument();
    expect(screen.getByRole("rowheader", { name: "2026" })).toBeInTheDocument();
    expect(heatColor("0.5")).toBe("rgba(52,211,153,0.75)");
    expect(heatColor("-0.05")).toBe("rgba(248,113,113,0.45)");
  });

  it("exposure bars, correlation and the rolling Sharpe chart", () => {
    render(<ExposureBars exposure={[...metrics().exposure, { market: "gold", value: "1", share: null }]} />);
    expect(screen.getByText("$150.00 (100%)")).toBeInTheDocument();
    expect(screen.getByText("gold")).toBeInTheDocument();
    render(<CorrelationTable correlation={metrics().correlation} />);
    expect(screen.getAllByText("0.25")).toHaveLength(2);
    const { unmount } = render(<RollingSharpe points={metrics().rolling_sharpe} />);
    expect(screen.getByRole("img", { name: "Rolling 30-day Sharpe ratio" })).toBeInTheDocument();
    expect(chart.setData).toHaveBeenCalledWith([{ time: 1795996800, value: 1.2 }]);
    unmount();
    expect(chart.remove).toHaveBeenCalled();
  });
});

describe("filters", () => {
  it("the form keeps the current filters", () => {
    render(<AnalyticsFilterForm filters={{ range: "1m", bot: "a", market: "crypto" }} bots={["a", "b"]} />);
    const form = screen.getByRole("form", { name: "Analytics filters" });
    expect(form).toHaveAttribute("method", "get");
    expect(screen.getByLabelText("Range")).toHaveValue("1m");
    expect(screen.getByLabelText("Bot")).toHaveValue("a");
    expect(screen.getByLabelText("Market")).toHaveValue("crypto");
  });

  it("parses the URL and drops anything unexpected", () => {
    expect(parseFilters({ range: "3m", bot: "a-1", market: "equity" })).toEqual({ range: "3m", bot: "a-1", market: "equity" });
    expect(parseFilters({ range: ["1y", "1m"], bot: "<script>", market: "gold" })).toEqual({
      range: "1y",
      bot: undefined,
      market: undefined,
    });
    expect(parseFilters({})).toEqual({ range: "all", bot: undefined, market: undefined });
  });
});

describe("MetricsSection", () => {
  it("renders every block with the bots in the filter", async () => {
    const seen: unknown[] = [];
    const load = async (f: unknown) => {
      seen.push(f);
      return { ok: true as const, data: metrics() };
    };
    render(await MetricsSection({ filters: { range: "1y" }, metrics: load, bots: ok([bot({ id: "zeta" })]) }));
    expect(seen).toEqual([{ range: "1y" }]);
    for (const title of ["Returns", "Trade quality", "Execution", "Attribution", "Monthly returns", "Strategy correlation"]) {
      expect(screen.getByRole("heading", { name: title })).toBeInTheDocument();
    }
    expect(screen.getByRole("option", { name: "zeta" })).toBeInTheDocument();
    expect(screen.getByText(/Not yet: MAE\/MFE/)).toBeInTheDocument();
  });

  it("says what failed and still offers the filters", async () => {
    render(await MetricsSection({ filters: { range: "all" }, metrics: fail("nope"), bots: fail("x") }));
    expect(screen.getByText(/Couldn't load analytics: nope/)).toBeInTheDocument();
    expect(screen.getByRole("form", { name: "Analytics filters" })).toBeInTheDocument();
  });

  it("reads its filters from the URL", async () => {
    const el = await MetricsFromSearch({ searchParams: Promise.resolve({ range: "1m" }) });
    expect(el.props.filters).toEqual({ range: "1m", bot: undefined, market: undefined });
  });
});
