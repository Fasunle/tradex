import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { REAUTH_REQUIRED } from "@tradex/api-client";
import { describe, expect, it } from "vitest";

import { ReauthProvider } from "@/components/auth/reauth-provider";
import { fakeApi } from "@/test/fake-api";
import { goals } from "@/test/fixtures";

import { GoalWizard, draftFrom, problem, type Draft } from "./goal-wizard";

const LIMITS = ["conservative", "moderate", "aggressive"].map((risk_level, i) => ({
  risk_level,
  risk_per_trade: ["0.005", "0.01", "0.015"][i],
  max_position: "0.15",
  max_crypto: "0.1",
  max_open_positions: 12,
  daily_loss: "0.025",
  weekly_loss: "0.05",
  cut_drawdown: "0.1",
  kill_drawdown: "0.12",
}));

const estimate = (realistic: boolean) => ({
  probability_of_target: realistic ? 0.62 : 0.08,
  median_annual_return: 0.11,
  median_max_drawdown: 0.09,
  p95_max_drawdown: 0.19,
  probability_drawdown_breach: 0.2,
  realistic,
  suggestions: realistic ? [] : ["Lower the target to about 11%/yr (the median outcome), or extend the horizon."],
  summary: "Target ...",
  source: { kind: "benchmark_proxy", label: "proxy: SPY history (no strategy results yet; run pnpm walkforward)", start: "", end: "" },
});

const stored = goals({
  stored: true,
  starting_capital: "10000",
  monthly_contribution: "500",
  target_annual_return: "0.12",
  horizon_years: "3",
  max_drawdown: "0.15",
});

function walkToReview(api: ReturnType<typeof fakeApi>["api"]) {
  render(
    <ReauthProvider>
      <GoalWizard initial={stored} api={api} />
    </ReauthProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Next" }));
  fireEvent.click(screen.getByRole("button", { name: "Next" }));
  fireEvent.click(screen.getByRole("button", { name: "Next" }));
}

describe("goal wizard helpers", () => {
  it("prefills from stored goals as percentages", () => {
    expect(draftFrom(stored)).toEqual({
      starting_capital: "10000",
      monthly_contribution: "500",
      target_pct: "12",
      horizon_years: "3",
      drawdown_pct: "15",
      risk_level: "moderate",
    });
    expect(draftFrom(goals()).starting_capital).toBe("");
  });

  const ok: Draft = draftFrom(stored);
  it.each([
    [0, { starting_capital: "" }, /starting capital/],
    [0, { starting_capital: "0" }, /starting capital/],
    [0, { monthly_contribution: "1.234" }, /contribution/],
    [1, { target_pct: "250" }, /Target/],
    [1, { target_pct: "x" }, /Target/],
    [1, { horizon_years: "16" }, /Horizon/],
    [1, { horizon_years: "0" }, /Horizon/],
    [2, { drawdown_pct: "40" }, /Max drawdown/],
    [2, { drawdown_pct: "1" }, /Max drawdown/],
  ])("step %i rejects %o", (step, change, message) => {
    expect(problem(step, { ...ok, ...change })).toMatch(message);
  });

  it("accepts valid steps", () => {
    for (const step of [0, 1, 2, 3]) expect(problem(step, ok)).toBeNull();
    expect(problem(0, { ...ok, monthly_contribution: "" })).toBeNull();
  });
});

describe("GoalWizard", () => {
  it("walks the steps, shows the limits and saves a realistic goal", async () => {
    const { api, calls } = fakeApi({
      "GET /goals/limits": { status: 200, body: LIMITS },
      "POST /goals/feasibility": { status: 200, body: estimate(true) },
      "PUT /goals": { status: 200, body: stored },
    });
    render(
      <ReauthProvider>
        <GoalWizard initial={stored} api={api} />
      </ReauthProvider>,
    );
    fireEvent.change(screen.getByLabelText("Starting capital (USD)"), { target: { value: "20000" } });
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.change(screen.getByLabelText("Target annual return (%)"), { target: { value: "10" } });
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByText(/Risk 1.0% per trade/)).toBeInTheDocument();
    expect(calls.find((c) => c.path === "/goals/limits")?.query).toBe("?max_drawdown=0.15");
    fireEvent.click(screen.getByRole("radio", { name: /conservative/i }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByText(/Looks realistic: 62% chance/)).toBeInTheDocument();
    expect(screen.getByText(/proxy: SPY history/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Save goals" }));
    expect(await screen.findByRole("status")).toHaveTextContent(/Saved/);
    const put = calls.find((c) => c.method === "PUT");
    expect(put?.body).toMatchObject({
      starting_capital: "20000",
      target_annual_return: "0.1",
      max_drawdown: "0.15",
      risk_level: "conservative",
      acknowledge_unrealistic: false,
    });
    expect(put?.headers.get("X-CSRF-Token")).toBe("csrf-1");
  });

  it("needs your acknowledgement to save an unrealistic goal", async () => {
    const { api, calls } = fakeApi({
      "GET /goals/limits": { status: 200, body: LIMITS },
      "POST /goals/feasibility": { status: 200, body: estimate(false) },
      "PUT /goals": { status: 200, body: stored },
    });
    walkToReview(api);
    expect(await screen.findByText(/Looks unrealistic: 8% chance/)).toBeInTheDocument();
    expect(screen.getByText(/Lower the target/)).toBeInTheDocument();
    const save = screen.getByRole("button", { name: "Save goals" });
    expect(save).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox", { name: "I understand the estimate" }));
    fireEvent.click(save);
    await screen.findByRole("status");
    expect(calls.find((c) => c.method === "PUT")?.body).toMatchObject({ acknowledge_unrealistic: true });
  });

  it("asks for a code when you loosen risk, and reports refusals", async () => {
    const { api } = fakeApi({
      "GET /goals/limits": { status: 200, body: LIMITS },
      "POST /goals/feasibility": { status: 409, body: { detail: "not enough history: run pnpm walkforward" } },
      "PUT /goals": [{ status: 403, body: { detail: REAUTH_REQUIRED } }, { status: 422, body: { detail: "bad" } }],
    });
    walkToReview(api);
    expect(await screen.findByText(/No estimate: not enough history/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Save goals" }));
    fireEvent.change(await screen.findByLabelText("Code"), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Not saved: bad");
  });

  it("says when you cancel the code prompt", async () => {
    const { api } = fakeApi({
      "GET /goals/limits": { status: 200, body: LIMITS },
      "POST /goals/feasibility": { status: 503, body: { detail: "engine down" } },
      "PUT /goals": { status: 403, body: { detail: REAUTH_REQUIRED } },
    });
    walkToReview(api);
    expect(await screen.findByText(/No estimate: engine down/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Save goals" }));
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Not saved: cancelled.");
  });

  it("blocks a step with an invalid value and lets you go back", async () => {
    const { api } = fakeApi({});
    render(
      <ReauthProvider>
        <GoalWizard initial={goals()} api={api} />
      </ReauthProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(screen.getByRole("alert")).toHaveTextContent(/starting capital/);
    fireEvent.change(screen.getByLabelText("Starting capital (USD)"), { target: { value: "5000" } });
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(screen.getByLabelText("Horizon (years)")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    await waitFor(() => expect(screen.getByLabelText("Starting capital (USD)")).toHaveValue("5000"));
  });
});
