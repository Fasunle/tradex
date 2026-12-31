import { fireEvent, render, screen, within } from "@testing-library/react";
import { REAUTH_REQUIRED } from "@tradex/api-client";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { ReauthProvider } from "@/components/auth/reauth-provider";
import { fakeApi } from "@/test/fake-api";
import { bot } from "@/test/fixtures";

import { BotCard, statusOf } from "./bot-card";
import { BotControls } from "./bot-controls";
import { CreateBotForm } from "./bot-forms";
import { DEFAULT_PERCENTS, limitsProblem, LossLimitsForm, LossStatus, toPercents, toRatios } from "./loss-limits";

vi.mock("next/navigation", () => ({ useRouter: () => ({ replace: vi.fn(), refresh: vi.fn(), push: vi.fn() }) }));

const command = (status: string) => ({
  status: 200,
  body: { id: "c1", kind: "x", status, actor: "me", reauthenticated: false, payload: {}, result: null, created_at: "", finished_at: null },
});
const queued = { status: 202, body: command("queued").body };
const noWait = { sleep: async () => {} };
const shell = (ui: ReactNode) => render(<ReauthProvider>{ui}</ReauthProvider>);
const halted = { ...bot().losses!, halted: true, blocked: "maximum loss reached: resume the bot with a reason" };

describe("percentages", () => {
  it("convert exactly both ways", () => {
    expect(toRatios(DEFAULT_PERCENTS)).toEqual({ stop_loss: "0.01", risk_per_trade: "0.005", daily_loss: "0.02", max_loss: "0.1" });
    expect(toPercents(bot().limits)).toEqual(DEFAULT_PERCENTS);
  });

  it.each([
    [{ stop_loss: "10" }, null],
    [{ stop_loss: "10.1" }, /Stop-loss per trade.*at most 10/],
    [{ risk_per_trade: "2.5" }, /Risk per trade.*at most 2/],
    [{ daily_loss: "0" }, /Daily loss.*above 0/],
    [{ max_loss: "-1" }, /Maximum loss/],
    [{ max_loss: "1e1" }, /Maximum loss/],
    [{ max_loss: "" }, /Maximum loss/],
  ])("%o → %s", (over, problem) => {
    const found = limitsProblem({ ...DEFAULT_PERCENTS, ...over });
    if (problem === null) expect(found).toBeNull();
    else expect(found).toMatch(problem);
  });
});

describe("LossLimitsForm", () => {
  it("saves all four limits, asking for a code when the API wants one", async () => {
    const { api, calls } = fakeApi({
      "PATCH /bots/crypto-trend": [{ status: 403, body: { detail: REAUTH_REQUIRED } }, queued],
      "GET /commands/c1": command("done"),
    });
    shell(<LossLimitsForm bot={bot()} api={api} wait={noWait} />);
    fireEvent.change(screen.getByLabelText(/^Stop-loss/), { target: { value: "2.5" } });
    fireEvent.click(screen.getByRole("button", { name: "Save limits" }));
    fireEvent.change(await screen.findByLabelText("Code"), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(await screen.findByText("Loss limits saved.")).toBeInTheDocument();
    expect(calls[0]?.body).toEqual({ limits: { stop_loss: "0.025", risk_per_trade: "0.005", daily_loss: "0.02", max_loss: "0.1" } });
  });

  it("sends nothing above a ceiling", () => {
    const { api, calls } = fakeApi({});
    shell(<LossLimitsForm bot={bot()} api={api} wait={noWait} />);
    fireEvent.change(screen.getByLabelText(/^Daily loss/), { target: { value: "6" } });
    fireEvent.click(screen.getByRole("button", { name: "Save limits" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Daily loss (% of allocation): above 0 and at most 5.");
    expect(calls).toHaveLength(0);
  });
});

it("a new bot can't be created with a limit above its ceiling", () => {
  const { api, calls } = fakeApi({});
  shell(<CreateBotForm strategies={["trend"]} api={api} wait={noWait} />);
  fireEvent.change(screen.getByLabelText("Name"), { target: { value: "b1" } });
  fireEvent.change(screen.getByLabelText(/^Maximum loss/), { target: { value: "50" } });
  fireEvent.click(screen.getByRole("button", { name: "Create bot" }));
  expect(screen.getByRole("alert")).toHaveTextContent(/Maximum loss/);
  expect(calls).toHaveLength(0);
});

describe("LossStatus", () => {
  it("shows each loss against its limit", () => {
    render(<LossStatus losses={bot().losses} />);
    expect(screen.getByText("$10.00 of $40.00 (25.0%)")).toBeInTheDocument();
    expect(screen.getByText("$50.00 of $200.00 (25.0%)")).toBeInTheDocument();
  });

  it("says when the engine hasn't checked yet", () => {
    render(<LossStatus losses={null} />);
    expect(screen.getByText(/Not checked yet/)).toBeInTheDocument();
  });
});

describe("a bot halted by its maximum loss", () => {
  it("says why on its card", () => {
    shell(<BotCard bot={bot({ losses: halted })} />);
    expect(screen.getByText("Halted: maximum loss")).toBeInTheDocument();
    expect(screen.getByText(/^Not trading: maximum loss reached/)).toBeInTheDocument();
    expect(statusOf({ status: "running", crashed: "boom", losses: halted }).label).toBe("Crashed");
  });

  it("resumes only with a written reason", async () => {
    const { api, calls } = fakeApi({ "POST /bots/crypto-trend/resume": queued, "GET /commands/c1": command("done") });
    shell(<BotControls bot={bot({ losses: halted })} api={api} wait={noWait} />);
    fireEvent.click(screen.getByRole("button", { name: "Resume" }));
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.getByRole("button", { name: "Resume" })).toBeDisabled();
    fireEvent.change(dialog.getByLabelText("Why is it safe to resume?"), { target: { value: "bad data day" } });
    fireEvent.click(dialog.getByRole("button", { name: "Resume" }));
    expect(await screen.findByText("Resumed.")).toBeInTheDocument();
    expect(calls[0]?.body).toEqual({ reason: "bad data day" });
  });
});
