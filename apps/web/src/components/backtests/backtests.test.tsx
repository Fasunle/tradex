import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { backtest, backtestSummary } from "@/test/fixtures";

import { BacktestChart, toLine } from "./backtest-chart";
import { BacktestDetail, BacktestFromParams, BacktestsOverview } from "./backtest-sections";
import { BacktestsTable, BacktestView } from "./backtests";

const chart = vi.hoisted(() => {
  const setData = vi.fn();
  const addSeries = vi.fn(() => ({ setData }));
  const remove = vi.fn();
  const createChart = vi.fn(() => ({ addSeries, remove, timeScale: () => ({ fitContent: vi.fn() }) }));
  return { setData, addSeries, remove, createChart };
});
vi.mock("lightweight-charts", () => ({ createChart: chart.createChart, LineSeries: "Line" }));

const ok = <T,>(data: T) => async () => ({ ok: true as const, data });
const fail = (status: number, detail = "down") => async () => ({ ok: false as const, status, detail });

describe("BacktestsTable", () => {
  it("lists the latest run per strategy with its headline numbers", () => {
    render(<BacktestsTable runs={[backtestSummary()]} />);
    expect(screen.getByRole("link", { name: "trend_rotation" })).toHaveAttribute("href", "/backtests/trend_rotation");
    expect(screen.getByText("+23.5%")).toBeInTheDocument();
    expect(screen.getByText("1.23")).toBeInTheDocument();
    expect(screen.getByText("-12.0%")).toBeInTheDocument();
    expect(screen.getByText("2024-01-01 → 2026-12-01")).toBeInTheDocument();
  });

  it("explains how to get results", () => {
    render(<BacktestsTable runs={[]} />);
    expect(screen.getByText(/pnpm walkforward --strategy/)).toBeInTheDocument();
  });
});

describe("BacktestView", () => {
  it("shows metrics, folds and parameter stability, with gaps for missing values", () => {
    render(<BacktestView run={backtest({ risk_level: "moderate" })} />);
    expect(screen.getByText(/objective sharpe/)).toHaveTextContent("moderate");
    expect(screen.getByRole("img", { name: "Out-of-sample equity of trend_rotation" })).toBeInTheDocument();
    expect(screen.getByText("42")).toBeInTheDocument(); // trades
    expect(screen.getByText(/In-sample sharpe .* 1.50 · out-of-sample —/)).toBeInTheDocument();
    expect(screen.getByText("top_n=2, trend_ma=150")).toBeInTheDocument();
    expect(screen.getByText("+5.0%")).toBeInTheDocument();
    expect(screen.getByRole("listitem")).toHaveTextContent("top_n: 2 ×1");
    expect(screen.getAllByText("—").length).toBeGreaterThan(2); // profit factor, CAGR, …
  });
});

describe("BacktestChart", () => {
  it("draws the curve and cleans up", () => {
    chart.addSeries.mockClear();
    const { unmount } = render(<BacktestChart points={backtest().equity} label="x" />);
    expect(chart.addSeries).toHaveBeenCalledTimes(1);
    expect(chart.setData).toHaveBeenCalledWith([
      { time: 1704067200, value: 10000 },
      { time: 1704153600, value: 10100.5 },
    ]);
    unmount();
    expect(chart.remove).toHaveBeenCalled();
  });

  it("keeps only strictly rising, valid times", () => {
    const pts = [
      { at: "2024-01-02T00:00:00Z", equity: "2" },
      { at: "2024-01-01T00:00:00Z", equity: "1" },
      { at: "garbage", equity: "3" },
    ];
    expect(toLine(pts)).toEqual([{ time: 1704153600, value: 2 }]);
  });
});

describe("backtest sections", () => {
  it("overview: the table or the error", async () => {
    render(await BacktestsOverview({ load: ok([backtestSummary()]) }));
    expect(screen.getByRole("link", { name: "trend_rotation" })).toBeInTheDocument();
    render(await BacktestsOverview({ load: fail(500, "no runs") }));
    expect(screen.getByText(/Couldn't load backtests: no runs/)).toBeInTheDocument();
  });

  it("detail: the run, not found, or the error", async () => {
    render(await BacktestDetail({ strategy: "trend_rotation", load: ok(backtest()) }));
    expect(screen.getByRole("heading", { name: "Folds" })).toBeInTheDocument();
    render(await BacktestDetail({ strategy: "nope", load: fail(404) }));
    expect(screen.getByText(/No walk-forward for nope/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "All backtests" })).toHaveAttribute("href", "/backtests");
    render(await BacktestDetail({ strategy: "x", load: fail(500, "boom") }));
    expect(screen.getByText(/Couldn't load the backtest: boom/)).toBeInTheDocument();
  });

  it("detail from the route params", async () => {
    const el = await BacktestFromParams({ params: Promise.resolve({ strategy: "trend%5Frotation" }) });
    expect(el.props.strategy).toBe("trend_rotation");
  });
});
