import { fireEvent, render, screen, within } from "@testing-library/react";
import { REAUTH_REQUIRED } from "@tradex/api-client";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { ReauthProvider } from "@/components/auth/reauth-provider";
import { fakeApi } from "@/test/fake-api";
import { portfolio } from "@/test/fixtures";

import { ControlsPanel, HaltButton } from "./controls";
import { ControlsSection } from "./controls-section";

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

const command = (status: string, result: unknown = null) => ({
  status: 200,
  body: { id: "c1", kind: "x", status, actor: "me", reauthenticated: false, payload: {}, result, created_at: "", finished_at: null },
});
const queued = { status: 202, body: command("queued").body };
const noWait = { sleep: async () => {} };
const OK = { killed: false, halted: false, reconciliation_halted: false, entries_enabled: true };

function shell(ui: ReactNode) {
  return render(<ReauthProvider>{ui}</ReauthProvider>);
}

function confirmIn(dialogButton: string) {
  fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: dialogButton }));
}

describe("HaltButton", () => {
  it("halts after one confirm, without a reason or a code", async () => {
    const { api, calls } = fakeApi({ "POST /controls/halt": queued, "GET /commands/c1": command("done") });
    shell(<HaltButton api={api} wait={noWait} />);
    fireEvent.click(screen.getByRole("button", { name: "Halt" }));
    expect(screen.getByRole("dialog")).toHaveTextContent(/exits every position/);
    confirmIn("Halt now");
    expect(await screen.findByRole("status")).toHaveTextContent("Halted.");
    expect(calls[0]?.body).toBeUndefined();
  });

  it("sends the reason when you give one", async () => {
    const { api, calls } = fakeApi({ "POST /controls/halt": queued, "GET /commands/c1": command("done") });
    shell(<HaltButton api={api} wait={noWait} />);
    fireEvent.click(screen.getByRole("button", { name: "Halt" }));
    fireEvent.change(screen.getByLabelText("Reason (optional)"), { target: { value: "  news shock " } });
    confirmIn("Halt now");
    await screen.findByRole("status");
    expect(calls[0]?.body).toEqual({ reason: "news shock" });
  });
});

describe("ControlsPanel", () => {
  it("shows breakers and keeps recovery disabled while nothing is tripped", () => {
    shell(<ControlsPanel breakers={OK} />);
    expect(screen.getByText("New entries allowed").nextSibling).toHaveTextContent("Yes");
    expect(screen.getByText("Kill switch", { selector: "dt" }).nextSibling).toHaveClass("text-emerald-400");
    expect(screen.getByRole("button", { name: "Re-arm" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Reset reconciliation halt" })).toBeDisabled();
  });

  it("re-arms with a written reason and a code", async () => {
    const { api, calls } = fakeApi({
      "POST /controls/rearm": [{ status: 403, body: { detail: REAUTH_REQUIRED } }, queued],
      "GET /commands/c1": command("done"),
    });
    shell(<ControlsPanel breakers={{ ...OK, killed: true, entries_enabled: false }} api={api} wait={noWait} />);
    expect(screen.getByText("Kill switch", { selector: "dt" }).nextSibling).toHaveClass("text-red-400");
    fireEvent.click(screen.getByRole("button", { name: "Re-arm" }));
    const confirm = within(screen.getByRole("dialog")).getByRole("button", { name: "Re-arm" });
    expect(confirm).toBeDisabled(); // a reason is required
    fireEvent.change(screen.getByLabelText("Why is it safe to re-arm?"), { target: { value: "feed fixed" } });
    fireEvent.click(confirm);
    fireEvent.change(await screen.findByLabelText("Code"), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(await screen.findByText("Re-armed.")).toBeInTheDocument();
    expect(calls[1]?.headers.get("X-Reauth-TOTP")).toBe("123456");
    expect(calls[1]?.body).toEqual({ reason: "feed fixed" });
  });

  it("resets a reconciliation halt", async () => {
    const { api, calls } = fakeApi({ "POST /controls/reconciliation/reset": queued, "GET /commands/c1": command("done") });
    shell(<ControlsPanel breakers={{ ...OK, reconciliation_halted: true }} api={api} wait={noWait} />);
    fireEvent.click(screen.getByRole("button", { name: "Reset reconciliation halt" }));
    fireEvent.change(screen.getByLabelText("What did you check?"), { target: { value: "positions match" } });
    confirmIn("Reset");
    expect(await screen.findByText("Reset.")).toBeInTheDocument();
    expect(calls[0]?.path).toBe("/controls/reconciliation/reset");
  });
});

describe("ControlsSection", () => {
  it("renders the panel, waits for the engine, or reports the error", async () => {
    shell(await ControlsSection({ load: async () => ({ ok: true, data: portfolio() }) }));
    expect(screen.getByRole("button", { name: "Re-arm" })).toBeInTheDocument();
    render(await ControlsSection({ load: async () => ({ ok: false, status: 503, detail: "x" }) }));
    expect(screen.getByText(/Waiting for the engine/)).toBeInTheDocument();
    render(await ControlsSection({ load: async () => ({ ok: false, status: 500, detail: "boom" }) }));
    expect(screen.getByText(/Couldn't load the breakers: boom/)).toBeInTheDocument();
  });
});
