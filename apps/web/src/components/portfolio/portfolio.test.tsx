import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { fakeApi } from "@/test/fake-api";
import { history, portfolio } from "@/test/fixtures";

import { EquityChart } from "./equity-chart";
import { EquityPanel } from "./equity-panel";
import { GoalProgress } from "./goal-progress";
import { HistorySection, PortfolioSection } from "./overview-sections";
import { PortfolioCards } from "./portfolio-cards";
import { PositionsTable } from "./positions-table";

const chart = vi.hoisted(() => {
  const setData = vi.fn();
  const addSeries = vi.fn<(...args: unknown[]) => { setData: typeof setData }>(() => ({ setData }));
  const remove = vi.fn();
  const fitContent = vi.fn();
  const createChart = vi.fn(() => ({ addSeries, remove, timeScale: () => ({ fitContent }) }));
  return { setData, addSeries, remove, createChart };
});
vi.mock("lightweight-charts", () => ({
  createChart: chart.createChart,
  LineSeries: "Line",
  AreaSeries: "Area",
}));

describe("PortfolioCards", () => {
  it("shows the engine's numbers exactly, with exposure as a share of capital", () => {
    render(<PortfolioCards portfolio={portfolio()} />);
    expect(screen.getByText("$10,100.00")).toBeInTheDocument();
    expect(screen.getByText("11.0%")).toBeInTheDocument();
    expect(screen.getByText("+$100.00")).toHaveClass("text-emerald-400");
    expect(screen.getByText("-$25.50")).toHaveClass("text-red-400");
    expect(screen.getByRole("link", { name: /2 proposals waiting/ })).toHaveAttribute("href", "/proposals");
    expect(screen.getByText("Trading")).toBeInTheDocument();
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("warns when the engine is stale or halted", () => {
    const halted = portfolio({
      stale: true,
      pending_approvals: 1,
      pnl_today: "0",
      breakers: { killed: true, halted: true, reconciliation_halted: false, entries_enabled: false },
    });
    render(<PortfolioCards portfolio={halted} />);
    expect(screen.getByRole("status")).toHaveTextContent(/No update from the engine/);
    expect(screen.getByText("Kill switch: halted")).toBeInTheDocument();
    expect(screen.getByText(/1 proposal waiting/)).toBeInTheDocument();
  });

  it.each([
    [{ killed: false, halted: false, reconciliation_halted: true, entries_enabled: false }, "Entries halted"],
    [{ killed: false, halted: false, reconciliation_halted: false, entries_enabled: false }, "Entries paused"],
  ])("labels the breaker state", (breakers, label) => {
    render(<PortfolioCards portfolio={portfolio({ breakers, pending_approvals: 0 })} />);
    expect(screen.getByText(label)).toBeInTheDocument();
  });
});

describe("PositionsTable", () => {
  it("lists positions with exact quantities", () => {
    render(<PositionsTable positions={portfolio().positions} />);
    const row = screen.getByRole("row", { name: /BTC\/USD/ });
    expect(within(row).getByText("0.02")).toBeInTheDocument();
    expect(within(row).getByText("$48,000.00")).toBeInTheDocument();
    expect(within(row).getByText("+$100.00")).toHaveClass("text-emerald-400");
  });

  it("handles losses, missing prices and no positions", () => {
    const [p] = portfolio().positions;
    const { rerender } = render(
      <PositionsTable positions={[{ ...p!, unrealized_pnl: "-5", last_price: null, stop: null }]} />,
    );
    expect(screen.getByText("-$5.00")).toHaveClass("text-red-400");
    expect(screen.getAllByText("—")).toHaveLength(2);
    rerender(<PositionsTable positions={[{ ...p!, unrealized_pnl: null }]} />);
    rerender(<PositionsTable positions={[]} />);
    expect(screen.getByText("No open positions.")).toBeInTheDocument();
  });
});

describe("GoalProgress", () => {
  it("compares your return with the path to the target", () => {
    render(<GoalProgress progress={history().goal_progress} />);
    expect(screen.getByText("+4.00%")).toBeInTheDocument();
    expect(screen.getByText("On track")).toBeInTheDocument();
    expect(screen.getByText("$13,310.00")).toBeInTheDocument();
    expect(screen.getByText("0.0% of 15.0%")).toBeInTheDocument();
  });

  it("says behind, and links to goals when there's no target", () => {
    const behind = { ...history().goal_progress!, on_track: false };
    const { rerender } = render(<GoalProgress progress={behind} />);
    expect(screen.getByText("Behind target")).toBeInTheDocument();
    rerender(<GoalProgress progress={null} />);
    expect(screen.getByRole("link", { name: "your goals" })).toHaveAttribute("href", "/settings/goals");
  });
});

describe("EquityPanel", () => {
  it("draws the chart and loads another range", async () => {
    const week = history({ range: "1w", summary: { ...history().summary, return_ex_deposits: "-0.010000" } });
    const { api, calls } = fakeApi({ "GET /portfolio/history": { status: 200, body: week } });
    render(<EquityPanel initial={history()} api={api} />);
    expect(screen.getByText("+4.00%")).toBeInTheDocument();
    expect(chart.createChart).toHaveBeenCalled();
    fireEvent.mouseDown(screen.getByRole("tab", { name: "1W" }));
    await waitFor(() => expect(screen.getByText("-1.00%")).toBeInTheDocument());
    expect(calls[0]?.query).toBe("?range=1w");
  });

  it("explains an empty history and a failed load", async () => {
    const { api } = fakeApi({ "GET /portfolio/history": { status: 500, body: { detail: "boom" } } });
    render(<EquityPanel initial={history({ points: [] })} api={api} />);
    expect(screen.getByText(/No equity history yet/)).toBeInTheDocument();
    fireEvent.mouseDown(screen.getByRole("tab", { name: "All" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't load that range.");
  });
});

describe("EquityChart", () => {
  it("adds the portfolio, benchmark and drawdown series and cleans up", () => {
    chart.addSeries.mockClear();
    const series = { growth: [], benchmark: [], drawdown: [] };
    const { unmount } = render(<EquityChart series={series} benchmark="SPY" />);
    expect(chart.addSeries).toHaveBeenCalledTimes(3);
    expect(chart.addSeries.mock.calls[2]?.[2]).toBe(1); // drawdown in its own pane
    expect(screen.getByRole("img", { name: "Equity vs SPY and drawdown" })).toBeInTheDocument();
    unmount();
    expect(chart.remove).toHaveBeenCalled();
  });
});

describe("overview sections", () => {
  it("render the portfolio, or say the engine hasn't published", async () => {
    render(await PortfolioSection({ load: async () => ({ ok: true, data: portfolio() }) }));
    expect(screen.getByText("Open positions")).toBeInTheDocument();
    render(await PortfolioSection({ load: async () => ({ ok: false, status: 503, detail: "x" }) }));
    expect(screen.getByText(/Waiting for the engine/)).toBeInTheDocument();
    render(await PortfolioSection({ load: async () => ({ ok: false, status: 500, detail: "boom" }) }));
    expect(screen.getByText(/Couldn't load the portfolio: boom/)).toBeInTheDocument();
  });

  it("render the history with goal progress, or the error", async () => {
    render(await HistorySection({ load: async () => ({ ok: true, data: history() }) }));
    expect(screen.getByText("Goal progress")).toBeInTheDocument();
    render(await HistorySection({ load: async () => ({ ok: false, status: 500, detail: "boom" }) }));
    expect(screen.getByText(/Couldn't load the history: boom/)).toBeInTheDocument();
  });
});
