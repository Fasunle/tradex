import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { botHealth, health, history } from "@/test/fixtures";

import { HealthSection } from "./analytics-sections";
import { HealthDot, HealthTable, LimitsCards } from "./health";

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

const ok = <T,>(data: T) => async () => ({ ok: true as const, data });
const fail = (detail: string) => async () => ({ ok: false as const, status: 500, detail });

describe("HealthTable", () => {
  it("shows each bot's status, numbers and suggestion, and the worst status per market", () => {
    const h = health({
      bots: [
        botHealth(),
        botHealth({
          bot_id: "eth-mr",
          status: "red",
          action: "Consider pausing.",
          reason: "broken: -9.0% over 30 days",
          live_return: "-0.090000",
        }),
        botHealth({ bot_id: "fresh", status: "unknown", days: 3, live_return: null, p10: null, p50: null }),
      ],
      markets: [
        { asset_class: "crypto", status: "red", bots: 2 },
        { asset_class: "equity", status: "unknown", bots: 1 },
      ],
    });
    render(<HealthTable health={h} />);
    const markets = screen.getByRole("list", { name: "Health per market" });
    expect(within(markets).getByText(/Crypto/)).toBeInTheDocument();
    expect(within(markets).getByText(/US stocks/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "eth-mr" })).toHaveAttribute("href", "/bots/eth-mr");
    expect(screen.getByText("Consider pausing.")).toBeInTheDocument();
    expect(screen.getByText("-9.0%")).toHaveClass("text-red-400");
    expect(screen.getByText("+3.0%")).toHaveClass("text-emerald-400");
    expect(screen.getAllByText("-4.0% / +2.5%")).toHaveLength(2);
    expect(screen.getByText("— / —")).toBeInTheDocument();
    expect(screen.getByText("Not enough data")).toBeInTheDocument();
    expect(screen.getByText(/nothing pauses a bot automatically/)).toBeInTheDocument();
  });

  it("points to bot creation when there are no bots", () => {
    render(<HealthTable health={health({ bots: [], markets: [] })} />);
    expect(screen.getByRole("link", { name: "Create one" })).toHaveAttribute("href", "/bots/new");
  });

  it("labels each dot for screen readers", () => {
    render(<HealthDot status="yellow" />);
    expect(screen.getByRole("img", { name: "Drifting" })).toHaveTextContent("🟡");
  });
});

describe("LimitsCards", () => {
  it("shows drawdown and today's loss against the limits", () => {
    render(<LimitsCards health={health()} />);
    expect(screen.getByText("5.0%")).toBeInTheDocument();
    expect(screen.getByText(/sizes halve at 10%, kill switch at 15%/)).toBeInTheDocument();
    expect(screen.getByText("-$120.00")).toBeInTheDocument();
    expect(screen.getByText(/breaker at -\$480.00/)).toBeInTheDocument();
    expect(screen.getByText(/25% of it used/)).toBeInTheDocument();
    expect(screen.getByText(/as of 2026-12-06 12:00 UTC/)).toBeInTheDocument();
  });

  it("copes with a gain today and an engine that hasn't published", () => {
    render(<LimitsCards health={health({ daily_pnl: "50", as_of: null, current_drawdown: null })} />);
    expect(screen.getByText(/no loss today/)).toBeInTheDocument();
    expect(screen.getByText(/engine hasn't published/)).toBeInTheDocument();
  });
});

describe("HealthSection", () => {
  it("renders limits, health and goal progress", async () => {
    const seen: string[] = [];
    const hist = async (range: string) => {
      seen.push(range);
      return { ok: true as const, data: history() };
    };
    render(await HealthSection({ health: ok(health()), history: hist }));
    expect(seen).toEqual(["all"]);
    expect(screen.getByRole("heading", { name: "Limits" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Health" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Goal progress" })).toBeInTheDocument();
  });

  it("says what failed", async () => {
    render(await HealthSection({ health: fail("no health"), history: fail("no history") }));
    expect(screen.getByText(/Couldn't load health: no health/)).toBeInTheDocument();
    expect(screen.getByText(/Couldn't load goal progress: no history/)).toBeInTheDocument();
  });
});
