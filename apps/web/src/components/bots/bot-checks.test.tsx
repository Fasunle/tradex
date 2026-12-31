import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { ReauthProvider } from "@/components/auth/reauth-provider";
import { fakeApi } from "@/test/fake-api";
import { botDetail } from "@/test/fixtures";

import { BotChecks, LastCheck, TestTradeProgress } from "./bot-checks";

const router = { replace: vi.fn(), refresh: vi.fn(), push: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

const NOW = new Date("2026-12-31T12:00:00Z");
const command = (status: string, result: unknown = null) => ({
  status: 200,
  body: { id: "c1", kind: "x", status, actor: "me", reauthenticated: false, payload: {}, result, created_at: "", finished_at: null },
});
const queued = { status: 202, body: command("queued").body };
const noWait = { sleep: async () => {} };
const shell = (ui: ReactNode) => render(<ReauthProvider>{ui}</ReauthProvider>);
const check = { at: "2026-12-31T11:59:00Z", prices_to: "2026-12-30T00:00:00Z", checked: { "BTC/USD": "not above its 200-day average" } };
const test = (over: object = {}) => ({
  symbol: "BTC/USD",
  stage: "approval" as const,
  proposal_id: "p 1",
  started_at: "2026-12-31T11:58:00Z",
  steps: [{ at: "2026-12-31T11:58:00Z", text: "Proposal for BTC/USD is waiting", ok: true }],
  ...over,
});

describe("Run now", () => {
  it("runs the bot, then reloads the page to show the reasons", async () => {
    router.refresh.mockClear();
    const { api, calls } = fakeApi({ "POST /bots/crypto-trend/run": queued, "GET /commands/c1": command("done") });
    shell(<BotChecks bot={botDetail()} now={NOW} api={api} wait={noWait} />);
    fireEvent.click(screen.getByRole("button", { name: "Run now" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Checked.");
    expect(calls[0]?.headers.get("Idempotency-Key")).toBeTruthy();
    expect(router.refresh).toHaveBeenCalled();
  });

  it("says why the engine refused", async () => {
    const { api } = fakeApi({
      "POST /bots/crypto-trend/run": queued,
      "GET /commands/c1": command("failed", { error: "the bot is stopped: resume it first" }),
    });
    shell(<BotChecks bot={botDetail()} now={NOW} api={api} wait={noWait} />);
    fireEvent.click(screen.getByRole("button", { name: "Run now" }));
    expect(await screen.findByRole("status")).toHaveTextContent("resume it first");
  });

  it("lists a reason per instrument and the age of the prices", () => {
    shell(<BotChecks bot={botDetail({ last_check: check })} now={NOW} />);
    expect(screen.getByText("BTC/USD")).toBeInTheDocument();
    expect(screen.getByText("not above its 200-day average")).toBeInTheDocument();
    expect(screen.getByText("Last check 2026-12-31 11:59 UTC, with daily prices up to 2026-12-30.")).toBeInTheDocument();
    expect(screen.queryByText(/prices are old/)).not.toBeInTheDocument();
  });

  it.each([
    ["crypto", "2026-12-29T00:00:00Z", false],
    ["crypto", "2026-12-28T00:00:00Z", true],
    ["equity", "2026-12-27T00:00:00Z", false],
    ["equity", "2026-12-26T00:00:00Z", true],
    ["fx", "2026-12-28T00:00:00Z", true],
  ])("%s prices from %s: old = %s", (market, prices_to, old) => {
    render(<LastCheck check={{ ...check, prices_to }} market={market} now={NOW} />);
    expect(screen.queryByText(/prices are old/) !== null).toBe(old);
  });

  it("says when there is no price history", () => {
    render(<LastCheck check={{ ...check, prices_to: null, checked: {} }} market="crypto" now={NOW} />);
    expect(screen.getByText(/No price history/)).toBeInTheDocument();
    expect(screen.getByText("Last check 2026-12-31 11:59 UTC.")).toBeInTheDocument();
  });
});

describe("Test trade", () => {
  it("starts after a confirmation", async () => {
    const { api, calls } = fakeApi({ "POST /bots/crypto-trend/test-trade": queued, "GET /commands/c1": command("done") });
    shell(<BotChecks bot={botDetail()} now={NOW} api={api} wait={noWait} />);
    fireEvent.click(screen.getByRole("button", { name: "Test trade" }));
    expect(calls).toHaveLength(0);
    expect(screen.getByText(/Nothing is bought until you approve/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Start" }));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Started."));
  });

  it("links to the proposal while it waits, and can't be started twice", () => {
    shell(<BotChecks bot={botDetail({ test_trade: test() })} now={NOW} />);
    expect(screen.getByRole("link", { name: "open the proposal" })).toHaveAttribute("href", "/proposals/p%201");
    expect(screen.getByRole("button", { name: "Test trade" })).toBeDisabled();
  });

  it.each([
    ["buying", "Buying", true],
    ["protecting", "Waiting for the stop loss", true],
    ["selling", "Selling", true],
    ["done", /^Passed/, false],
    ["failed", "Failed", false],
    ["stuck", /try again/, false],
  ] as const)("%s", (stage, label, locked) => {
    shell(<BotChecks bot={botDetail({ test_trade: test({ stage }) })} now={NOW} />);
    expect(screen.getByText(label)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Test trade" }).hasAttribute("disabled")).toBe(locked);
    expect(screen.queryByRole("link", { name: "open the proposal" })).not.toBeInTheDocument();
  });

  it("marks the step that failed", () => {
    const steps = [
      { at: "2026-12-31T11:58:00Z", text: "Bought", ok: true },
      { at: "2026-12-31T11:59:07Z", text: "The stop loss was refused", ok: false },
    ];
    render(<TestTradeProgress test={test({ stage: "failed", steps })} />);
    expect(screen.getByText("The stop loss was refused")).toHaveClass("text-red-400");
    expect(screen.getByText("Bought")).not.toHaveClass("text-red-400");
    expect(screen.getByText("11:59:07")).toBeInTheDocument();
  });

  it("is only offered to crypto bots", () => {
    shell(<BotChecks bot={botDetail({ asset_class: "equity" })} now={NOW} />);
    expect(screen.queryByRole("button", { name: "Test trade" })).not.toBeInTheDocument();
    expect(screen.getByText(/Only for crypto bots/)).toBeInTheDocument();
  });
});
