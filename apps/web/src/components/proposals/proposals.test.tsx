import { fireEvent, render, screen } from "@testing-library/react";
import { REAUTH_REQUIRED } from "@tradex/api-client";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ReauthProvider } from "@/components/auth/reauth-provider";
import { fakeApi } from "@/test/fake-api";
import { proposal, report } from "@/test/fixtures";

import { ProposalActions } from "./proposal-actions";
import { ProposalList, minutesLeft } from "./proposal-list";
import { ProposalDetail, ProposalFromParams, ProposalInbox } from "./proposal-sections";
import { Thesis, safeHref } from "./thesis";

const router = { replace: vi.fn(), refresh: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("next/server", () => ({ connection: async () => {} }));

beforeEach(() => {
  router.refresh.mockClear();
});

const NOW = new Date("2026-12-06T11:30:00Z");
const command = (status: string, result: unknown = null) => ({
  status: 200,
  body: { id: "c1", kind: "approve_proposal", status, actor: "me", reauthenticated: false, payload: {}, result, created_at: "", finished_at: null },
});
const noWait = { sleep: async () => {} };

function withReauth(ui: ReactNode) {
  return render(<ReauthProvider>{ui}</ReauthProvider>);
}

describe("ProposalList", () => {
  it("shows each proposal with its risk decision, research and expiry", () => {
    render(
      <ReauthProvider>
        <ProposalList proposals={[proposal(), proposal({ id: "p2", symbol: "SOL/USD", status: "approved", decided_by: "me", research: null })]} now={NOW} />
      </ReauthProvider>,
    );
    expect(screen.getByRole("link", { name: "Buy 0.5 ETH/USD" })).toHaveAttribute("href", "/proposals/p1");
    expect(screen.getByText("buy · 4/5")).toBeInTheDocument();
    expect(screen.getByText(/expires in 30 min/)).toBeInTheDocument();
    expect(screen.getByText(/by me/)).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Approve" })).toHaveLength(1); // only the pending one
  });

  it("says when there's nothing to approve", () => {
    render(<ProposalList proposals={[]} now={NOW} />);
    expect(screen.getByText(/No proposals yet/)).toBeInTheDocument();
  });

  it("counts down to expiry and stops at zero", () => {
    expect(minutesLeft("2026-12-06T12:00:00Z", NOW)).toBe(30);
    expect(minutesLeft("2026-12-06T11:00:00Z", NOW)).toBe(0);
  });
});

describe("ProposalActions", () => {
  it("approves once and shows the engine's outcome", async () => {
    const { api, calls } = fakeApi({
      "POST /proposals/p1/approve": { status: 202, body: command("queued").body },
      "GET /commands/c1": [command("queued"), command("done", { status: "approved" })],
    });
    withReauth(<ProposalActions id="p1" expired={false} api={api} wait={noWait} />);
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Approved");
    const post = calls.find((c) => c.method === "POST")!;
    expect(post.headers.get("X-CSRF-Token")).toBe("csrf-1");
    expect(post.headers.get("Idempotency-Key")).toMatch(/^[0-9a-f-]{36}$/);
    expect(router.refresh).toHaveBeenCalled();
  });

  it("rejects with a reason and reports a failed command", async () => {
    const { api, calls } = fakeApi({
      "POST /proposals/p1/reject": { status: 202, body: command("queued").body },
      "GET /commands/c1": command("failed", { error: "unknown proposal" }),
    });
    withReauth(<ProposalActions id="p1" expired={false} api={api} wait={noWait} />);
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    fireEvent.change(screen.getByLabelText("Reason (optional)"), { target: { value: "too extended" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm reject" }));
    expect(await screen.findByRole("status")).toHaveTextContent("failed: unknown proposal");
    expect(calls[0]?.body).toEqual({ reason: "too extended" });
  });

  it("can go back from rejecting, and shows API refusals", async () => {
    const { api } = fakeApi({ "POST /proposals/p1/approve": { status: 409, body: { detail: "key reused" } } });
    withReauth(<ProposalActions id="p1" expired={false} api={api} wait={noWait} />);
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Not sent: key reused");
  });

  it("asks for a code when the API wants one, and says when you cancel", async () => {
    const { api } = fakeApi({ "POST /proposals/p1/approve": { status: 403, body: { detail: REAUTH_REQUIRED } } });
    withReauth(<ProposalActions id="p1" expired={false} api={api} wait={noWait} />);
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Cancelled.");
  });

  it("can't approve an expired proposal", () => {
    withReauth(<ProposalActions id="p1" expired api={fakeApi({}).api} />);
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
    expect(screen.getByText("Expired")).toBeInTheDocument();
  });
});

describe("Thesis", () => {
  it("renders the full report as text, with only http(s) links", () => {
    const evil = report({ report: { ...report().report, thesis: "<script>alert(1)</script>" } });
    const { container } = render(<Thesis report={evil} />);
    expect(screen.getByText("<script>alert(1)</script>")).toBeInTheDocument();
    expect(container.querySelector("script")).toBeNull();
    expect(screen.getByRole("link", { name: "Exchange filing" })).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.getByText(/Bad link \(link removed\)/)).toBeInTheDocument();
    expect(screen.getByText("Bull case text.")).toBeInTheDocument();
    expect(screen.getByText("Close below 2,700.")).toBeInTheDocument();
    expect(screen.getByText("Thin weekend liquidity")).toBeInTheDocument();
  });

  it("copes with a sparse report and flags unverified sources", () => {
    render(<Thesis report={report({ unverified_sources: 2, report: { thesis: 5, risks: "x", red_flags: [1] } })} />);
    expect(screen.getByText(/2 unverified source/)).toBeInTheDocument();
    expect(screen.queryByText("Risks")).toBeNull();
  });

  it("only accepts web links", () => {
    expect(safeHref("https://a.example/x")).toBe("https://a.example/x");
    expect(safeHref("ftp://a.example")).toBeNull();
    expect(safeHref("not a url")).toBeNull();
    expect(safeHref(7)).toBeNull();
  });
});

describe("proposal sections", () => {
  it("render the inbox or the error", async () => {
    render(<ReauthProvider>{await ProposalInbox({ load: async () => ({ ok: true, data: [proposal()] }) })}</ReauthProvider>);
    expect(screen.getByText(/ETH\/USD/)).toBeInTheDocument();
    render(await ProposalInbox({ load: async () => ({ ok: false, status: 500, detail: "boom" }) }));
    expect(screen.getByText(/Couldn't load proposals: boom/)).toBeInTheDocument();
  });

  it("render one proposal with its thesis", async () => {
    const ui = await ProposalDetail({
      id: "p1",
      loadAll: async () => ({ ok: true, data: [proposal()] }),
      loadOne: async () => ({ ok: true, data: report() }),
    });
    render(<ReauthProvider>{ui}</ReauthProvider>);
    expect(screen.getByText("The full thesis, longer than the summary.")).toBeInTheDocument();
  });

  it("explain a missing proposal, report or error", async () => {
    const all = async () => ({ ok: true as const, data: [proposal({ research: null, status: "rejected" })] });
    render(await ProposalDetail({ id: "nope", loadAll: all }));
    expect(screen.getByText(/Proposal not found/)).toBeInTheDocument();
    render(await ProposalDetail({ id: "p1", loadAll: all }));
    expect(screen.getByText(/No research report/)).toBeInTheDocument();
    render(
      await ProposalDetail({
        id: "p1",
        loadAll: async () => ({ ok: true, data: [proposal({ status: "rejected" })] }),
        loadOne: async () => ({ ok: false, status: 404, detail: "gone" }),
      }),
    );
    expect(screen.getByText(/Couldn't load the research report: gone/)).toBeInTheDocument();
    render(await ProposalDetail({ id: "p1", loadAll: async () => ({ ok: false, status: 500, detail: "down" }) }));
    expect(screen.getByText(/Couldn't load proposals: down/)).toBeInTheDocument();
  });
});

describe("ProposalFromParams", () => {
  it("decodes the id from the URL", async () => {
    const ui = await ProposalFromParams({ params: Promise.resolve({ id: "p%201" }) });
    expect((ui as { props: { id: string } }).props.id).toBe("p 1");
  });
});
