import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { journal, journalTrade, missedTrade } from "@/test/fixtures";

import { Comparison, factText, JournalSummary, MissedList, TradeList } from "./journal";
import { JournalFromSearch, journalFilters, JournalView } from "./journal-sections";

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

describe("journalFilters", () => {
  it("keeps known values and drops the rest", () => {
    expect(journalFilters({ result: "lost", bot: "b1" })).toEqual({ result: "lost", bot: "b1" });
    expect(journalFilters({ result: ["won", "x"] })).toEqual({ result: "won", bot: undefined });
    expect(journalFilters({ result: "even" }).result).toBe("even");
    expect(journalFilters({ result: "drop", bot: "../x" })).toEqual({ result: undefined, bot: undefined });
  });
});

describe("JournalSummary", () => {
  it("shows totals, filters that keep the bot, and the export", () => {
    render(<JournalSummary journal={journal()} filters={{ result: "won", bot: "b1" }} />);
    expect(screen.getByText("1 won")).toBeInTheDocument();
    expect(screen.getByText("+$1.50")).toHaveClass("text-emerald-400");
    expect(screen.getByText("(b1 only)")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Won" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "Lost" })).toHaveAttribute("href", "/journal?result=lost&bot=b1");
    expect(screen.getByRole("link", { name: /Download everything/ })).toHaveAttribute("href", "/api/journal/export.csv");
  });

  it("links to the plain page without filters", () => {
    render(<JournalSummary journal={journal()} filters={{}} />);
    expect(screen.getByRole("link", { name: "All" })).toHaveAttribute("href", "/journal");
  });
});

describe("TradeList", () => {
  it("shows the result, the reasons and the market of each trade", () => {
    render(<TradeList trades={journal().trades} />);
    const [, won, lost] = screen.getAllByRole("row");
    expect(within(won!).getByText("Won +$3.50")).toHaveClass("text-emerald-400");
    expect(within(won!).getByText("+3.5% · 3.50× the planned loss")).toBeInTheDocument();
    expect(within(won!).getByText("Bought: RSI(2) 4.0 in uptrend")).toBeInTheDocument();
    expect(within(won!).getByText("Change over 60 bars")).toBeInTheDocument();
    expect(within(won!).queryByText("Above its 200-bar average")).toBeNull(); // unknown
    expect(within(won!).getByText(/Market: normal · Settings: {"entry_rsi":10}/)).toBeInTheDocument();
    expect(within(lost!).getByText("Lost -$2.00")).toHaveClass("text-red-400");
    expect(within(lost!).getByText("Sold: stop loss")).toBeInTheDocument();
  });

  it("copes with a trade from before the journal, and with none", () => {
    const old = journalTrade({ strategy: null, entry_reason: null, facts: {}, regime: null, r_multiple: null, hold_hours: null, opened_at: null });
    render(<TradeList trades={[old]} />);
    expect(screen.getByText(/not recorded/)).toBeInTheDocument();
    expect(screen.queryByText(/Market and settings/)).toBeNull();
    render(<TradeList trades={[]} />);
    expect(screen.getByText("No closed trades here yet.")).toBeInTheDocument();
  });
});

describe("MissedList", () => {
  it("says what the bot wanted and what happened", () => {
    render(<MissedList missed={[missedTrade({ outcome: "signal_only", regime: "risk_off", facts: { custom: 1.5 } })]} />);
    expect(screen.getByText(/What happened: signal only \(nobody approved it in time\)/)).toBeInTheDocument();
    expect(screen.getByText(/Market: cautious/)).toBeInTheDocument();
    expect(screen.getByText("custom")).toBeInTheDocument(); // a fact this page doesn't know yet
    render(<MissedList missed={[]} />);
    expect(screen.getByText("None so far.")).toBeInTheDocument();
  });
});

describe("Comparison", () => {
  it("waits for enough trades, then compares", () => {
    render(<Comparison journal={journal()} />);
    expect(screen.getByText(/Needs 10 wins and 10 losses/)).toBeInTheDocument();
    render(<Comparison journal={journal({ comparison: [{ fact: "return_20", won: 0.05, lost: -0.02 }] })} />);
    expect(screen.getByText("+5.0%")).toBeInTheDocument();
    expect(screen.getByText("-2.0%")).toBeInTheDocument();
    expect(screen.getByText(/often luck/)).toBeInTheDocument();
  });

  it("formats fractions as percent and the rest as numbers", () => {
    expect(factText("return_5", 0.01)).toBe("+1.0%");
    expect(factText("rsi_2", 4)).toBe("4.00");
  });
});

describe("JournalView", () => {
  it("loads with the URL's filters, or says what failed", async () => {
    const load = vi.fn(async () => ({ ok: true as const, data: journal() }));
    render(await JournalView({ filters: { result: "won" }, load }));
    expect(load).toHaveBeenCalledWith({ result: "won" });
    for (const name of ["Closed trades", "Winners against losers", "Buys that never happened"]) {
      expect(screen.getByRole("heading", { name })).toBeInTheDocument();
    }
    render(await JournalView({ filters: {}, load: async () => ({ ok: false, status: 500, detail: "down" }) }));
    expect(screen.getByText("Couldn't load the journal: down")).toBeInTheDocument();
  });

  it("reads the search params", async () => {
    const ui = await JournalFromSearch({ searchParams: Promise.resolve({ result: "lost" }) });
    expect((ui as { props: { filters: unknown } }).props.filters).toEqual({ result: "lost", bot: undefined });
  });
});
