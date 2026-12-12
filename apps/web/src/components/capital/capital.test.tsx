import { fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { ReauthProvider } from "@/components/auth/reauth-provider";
import { fakeApi } from "@/test/fake-api";
import { account, capital, history, ledgerEntry, portfolio, transfer } from "@/test/fixtures";

import { CapitalCards, Exports, SweepHistory, TransfersTable } from "./capital";
import { CapitalSection } from "./capital-section";
import { SimulatedTransfers } from "./simulated-transfers";

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

const command = (status: string) => ({
  status: 200,
  body: { id: "c1", kind: "x", status, actor: "me", reauthenticated: false, payload: {}, result: null, created_at: "", finished_at: null },
});
const noWait = { sleep: async () => {} };
const ok = <T,>(data: T) => async () => ({ ok: true as const, data });
const fail = (status: number, detail = "down") => async () => ({ ok: false as const, status, detail });

function shell(ui: ReactNode) {
  return render(<ReauthProvider>{ui}</ReauthProvider>);
}

describe("CapitalCards", () => {
  it("shows the totals, what you have back and the return excluding deposits", () => {
    render(<CapitalCards capital={capital()} returnExDeposits="0.081234" />);
    expect(screen.getByText("$10,050.00")).toBeInTheDocument();
    expect(screen.getByText("+$800.00")).toHaveClass("text-emerald-400");
    expect(screen.getByText("+8.12%")).toHaveClass("text-emerald-400");
    expect(screen.getByText("You have taken out $500.00 of the $10,000.00 you put in.")).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull(); // one venue: no breakdown
  });

  it("breaks down several venues and handles losses and no history", () => {
    const two = capital({
      accounts: [account(), account({ venue: "kraken", trading_capital: "300" })],
      totals: [account({ venue: "all", realized_pnl: "-40" })],
    });
    render(<CapitalCards capital={two} returnExDeposits={null} />);
    expect(screen.getByRole("cell", { name: "kraken" })).toBeInTheDocument();
    expect(screen.getByText("-$40.00")).toHaveClass("text-red-400");
    expect(screen.getAllByText("—").length).toBeGreaterThan(0);
  });

  it("says when nothing is recorded yet", () => {
    render(<CapitalCards capital={capital({ accounts: [], totals: [] })} returnExDeposits={null} />);
    expect(screen.getByText(/No money recorded yet/)).toBeInTheDocument();
  });
});

describe("capital lists", () => {
  it("show sweeps, transfers and the CSV links", () => {
    render(
      <>
        <SweepHistory sweeps={[ledgerEntry(), ledgerEntry({ id: 8, reference: null, occurred_at: null })]} />
        <TransfersTable transfers={[transfer(), transfer({ id: 2, amount: "-250" })]} />
        <Exports />
      </>,
    );
    expect(screen.getByText("50% of realized P&L")).toBeInTheDocument();
    expect(screen.getByText("—")).toBeInTheDocument(); // sweep without a date
    expect(screen.getByText("-$250.00")).toHaveClass("text-red-400");
    expect(screen.getByRole("link", { name: "Capital ledger (CSV)" })).toHaveAttribute("href", "/api/capital/export.csv?kind=ledger");
    expect(screen.getByText(/Not tax advice/)).toBeInTheDocument();
  });

  it("say when there's nothing yet", () => {
    render(
      <>
        <SweepHistory sweeps={[]} />
        <TransfersTable transfers={[]} />
      </>,
    );
    expect(screen.getByText(/No sweeps yet/)).toBeInTheDocument();
    expect(screen.getByText(/No deposits or withdrawals/)).toBeInTheDocument();
  });
});

describe("SimulatedTransfers", () => {
  it("deposits and withdraws simulated cash", async () => {
    const { api, calls } = fakeApi({
      "POST /capital/simulated-deposit": { status: 202, body: command("queued").body },
      "POST /capital/simulated-withdrawal": { status: 202, body: command("queued").body },
      "GET /commands/c1": command("done"),
    });
    shell(<SimulatedTransfers api={api} wait={noWait} />);
    fireEvent.change(screen.getByLabelText("Amount (USD)"), { target: { value: "1000" } });
    fireEvent.change(screen.getByLabelText("Memo (optional)"), { target: { value: "test" } });
    fireEvent.click(screen.getByRole("button", { name: "Simulate deposit" }));
    expect(await screen.findByText(/Deposited/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Simulate withdrawal" }));
    expect(await screen.findByText("Withdrawn.")).toBeInTheDocument();
    expect(calls.filter((c) => c.method === "POST").map((c) => [c.path, c.body])).toEqual([
      ["/capital/simulated-deposit", { amount: "1000", memo: "test" }],
      ["/capital/simulated-withdrawal", { amount: "1000", memo: "test" }],
    ]);
  });

  it("refuses a bad amount before sending", () => {
    const { api, calls } = fakeApi({});
    shell(<SimulatedTransfers api={api} wait={noWait} />);
    fireEvent.click(screen.getByRole("button", { name: "Simulate deposit" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Enter an amount");
    fireEvent.change(screen.getByLabelText("Amount (USD)"), { target: { value: "0" } });
    fireEvent.click(screen.getByRole("button", { name: "Simulate withdrawal" }));
    expect(calls).toHaveLength(0);
  });
});

describe("CapitalSection", () => {
  const loaders = {
    capital: ok(capital()),
    history: ok(history()),
    portfolio: ok(portfolio()),
    sweeps: ok([ledgerEntry()]),
    transfers: ok([transfer()]),
  };

  it("shows everything, with simulated transfers when the engine can simulate them", async () => {
    shell(await CapitalSection({ ...loaders, portfolio: ok(portfolio({ simulated_transfers: true })) }));
    expect(screen.getByText("Trading capital")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Simulate deposit" })).toBeInTheDocument();
    expect(screen.queryByText(/Alpaca paper account/)).toBeNull();
  });

  it("on Alpaca paper explains how to change the balance instead of offering forms that fail", async () => {
    // Regression: the forms showed in any paper mode and the engine always refused them.
    shell(await CapitalSection(loaders));
    expect(screen.queryByRole("button", { name: "Simulate deposit" })).toBeNull();
    expect(screen.getByRole("heading", { name: "Deposits in paper mode" })).toBeInTheDocument();
    expect(screen.getByText(/reset your Alpaca paper account/)).toBeInTheDocument();
  });

  it("shows neither in live mode or when the mode is unknown", async () => {
    shell(await CapitalSection({ ...loaders, portfolio: ok(portfolio({ mode: "live", simulated_transfers: true })) }));
    expect(screen.queryByRole("button", { name: "Simulate deposit" })).toBeNull();
    expect(screen.queryByText(/Alpaca paper account/)).toBeNull();
    shell(await CapitalSection({ ...loaders, portfolio: fail(503) }));
    expect(screen.queryByRole("button", { name: "Simulate deposit" })).toBeNull();
    expect(screen.queryByText(/Alpaca paper account/)).toBeNull();
  });

  it("reports each failed part", async () => {
    render(
      await CapitalSection({
        capital: fail(500, "no capital"),
        history: fail(500),
        portfolio: fail(503),
        sweeps: fail(500, "no sweeps"),
        transfers: fail(500, "no transfers"),
      }),
    );
    expect(screen.getByText("Couldn't load capital: no capital")).toBeInTheDocument();
    expect(screen.getByText("Couldn't load sweeps: no sweeps")).toBeInTheDocument();
    expect(screen.getByText("Couldn't load transfers: no transfers")).toBeInTheDocument();
  });

  it("shows the cards without a return when the history fails", async () => {
    shell(await CapitalSection({ ...loaders, history: fail(500) }));
    expect(screen.getByText("Return excluding deposits").nextSibling).toHaveTextContent("—");
  });
});
