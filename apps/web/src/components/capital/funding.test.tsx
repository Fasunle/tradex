import { fireEvent, render, screen } from "@testing-library/react";
import { REAUTH_REQUIRED } from "@tradex/api-client";
import { describe, expect, it, vi } from "vitest";

import { ReauthProvider } from "@/components/auth/reauth-provider";
import { fakeApi } from "@/test/fake-api";
import { account, capital } from "@/test/fixtures";

import { FundingNotice } from "./funding-notice";
import { MoveMoney } from "./move-money";

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

const body = (status: string) => ({
  id: "c1", kind: "x", status, actor: "me", reauthenticated: false, payload: {}, result: null, created_at: "", finished_at: null,
});
const queued = { status: 202, body: body("queued") };
const noWait = { sleep: async () => {} };

function shell(routes: Parameters<typeof fakeApi>[0]) {
  const fake = fakeApi(routes);
  render(
    <ReauthProvider>
      <MoveMoney api={fake.api} wait={noWait} />
    </ReauthProvider>,
  );
  return fake.calls;
}

const enter = (value: string) => fireEvent.change(screen.getByLabelText("Amount to move (USD)"), { target: { value } });

describe("MoveMoney", () => {
  it("moves money both ways", async () => {
    const calls = shell({
      "POST /capital/cap-raise": queued,
      "POST /capital/lock": queued,
      "GET /commands/c1": { status: 200, body: body("done") },
    });
    enter("5000");
    fireEvent.click(screen.getByRole("button", { name: "Move to trading" }));
    expect(await screen.findByText(/Bots can use it/)).toBeInTheDocument();
    enter("250.50");
    fireEvent.click(screen.getByRole("button", { name: "Move to vault" }));
    expect(await screen.findByText(/Bots can't use it/)).toBeInTheDocument();
    expect(calls.filter((c) => c.method === "POST").map((c) => [c.path, c.body])).toEqual([
      ["/capital/cap-raise", { amount: "5000", memo: "" }],
      ["/capital/lock", { amount: "250.50", memo: "" }],
    ]);
  });

  it("asks for a code before raising trading capital", async () => {
    shell({ "POST /capital/cap-raise": { status: 403, body: { detail: REAUTH_REQUIRED } } });
    enter("5000");
    fireEvent.click(screen.getByRole("button", { name: "Move to trading" }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it.each(["", "0", "-5", "abc", "1.234"])("refuses %j before sending", (value) => {
    const calls = shell({});
    enter(value);
    fireEvent.click(screen.getByRole("button", { name: "Move to trading" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Enter an amount");
    expect(calls).toHaveLength(0);
  });
});

describe("FundingNotice", () => {
  const show = async (data: ReturnType<typeof capital>) => render(await FundingNotice({ load: async () => ({ ok: true, data }) }));

  it("links to the capital page when everything is in the vault", async () => {
    await show(capital({ totals: [account({ trading_capital: "0.0000000000", vault: "100000" })] }));
    expect(screen.getByRole("status")).toHaveTextContent("Trading capital is $0");
    expect(screen.getByRole("link", { name: "Move money from the vault" })).toHaveAttribute("href", "/capital");
  });

  it("says how to record the balance on a new install", async () => {
    await show(capital({ accounts: [], totals: [] }));
    expect(screen.getByRole("status")).toHaveTextContent("pnpm engine");
  });

  it("is silent when bots are funded or the API is down", async () => {
    await show(capital());
    expect(await FundingNotice({ load: async () => ({ ok: false, status: 503, detail: "down" }) })).toBeNull();
    expect(screen.queryByRole("status")).toBeNull();
  });
});
