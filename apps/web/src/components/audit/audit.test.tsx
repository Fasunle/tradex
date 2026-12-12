import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { fakeApi } from "@/test/fake-api";
import { auditEntry } from "@/test/fixtures";

import { VerifyChain } from "./audit";
import { AuditFromSearch, AuditLog, pageCursor } from "./audit-section";

const ok = <T,>(data: T) => async () => ({ ok: true as const, data });

describe("VerifyChain", () => {
  it("reports an intact chain", async () => {
    const { api } = fakeApi({ "GET /audit/verify": { status: 200, body: { entries: 120, ok: true, broken_at: null } } });
    render(<VerifyChain api={api} />);
    fireEvent.click(screen.getByRole("button", { name: "Verify chain" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Chain intact: 120 entries.");
  });

  it("reports where the chain breaks, or why it couldn't check", async () => {
    const { api } = fakeApi({
      "GET /audit/verify": [
        { status: 200, body: { entries: 9, ok: false, broken_at: 7 } },
        { status: 200, body: { entries: 9, ok: false, broken_at: null } },
        { status: 500, body: { detail: "db down" } },
      ],
    });
    render(<VerifyChain api={api} />);
    const button = screen.getByRole("button", { name: "Verify chain" });
    fireEvent.click(button);
    expect(await screen.findByText(/Chain broken at entry #7/)).toHaveClass("text-red-400");
    fireEvent.click(button);
    expect(await screen.findByText(/Chain broken at entry #\?/)).toBeInTheDocument();
    fireEvent.click(button);
    expect(await screen.findByText("Couldn't verify: db down")).toBeInTheDocument();
  });
});

describe("AuditLog", () => {
  it("shows entries with their payload as text and pages back", async () => {
    const page = Array.from({ length: 50 }, (_, i) => auditEntry({ id: 100 - i, payload: { html: "<b>x</b>" } }));
    render(await AuditLog({ load: ok(page) }));
    expect(screen.getAllByText("command.halt")).toHaveLength(50);
    expect(screen.getAllByText(/"html": "<b>x<\/b>"/)[0]).toBeInTheDocument(); // text, not markup
    expect(screen.getByRole("link", { name: "Older" })).toHaveAttribute("href", "/audit?before=51");
    expect(screen.queryByRole("link", { name: "Newest" })).toBeNull();
  });

  it("says when there's nothing (older) and links back to the newest", async () => {
    render(await AuditLog({ load: ok([]) }));
    expect(screen.getByText("Nothing audited yet.")).toBeInTheDocument();
    render(await AuditLog({ before: 5, load: ok([auditEntry()]) }));
    expect(screen.getByRole("link", { name: "Newest" })).toHaveAttribute("href", "/audit");
    expect(screen.queryByRole("link", { name: "Older" })).toBeNull(); // short page: the end
    render(await AuditLog({ before: 5, load: ok([]) }));
    expect(screen.getByText("No older entries.")).toBeInTheDocument();
  });

  it("reports a failed load", async () => {
    render(await AuditLog({ load: async () => ({ ok: false, status: 500, detail: "boom" }) }));
    expect(screen.getByText("Couldn't load the audit log: boom")).toBeInTheDocument();
  });
});

describe("pageCursor", () => {
  it.each([
    [undefined, undefined],
    ["51", 51],
    [["7", "8"], 7],
    ["0", undefined],
    ["-1", undefined],
    ["1e3", undefined],
    ["x", undefined],
  ])("%o → %o", (raw, cursor) => {
    expect(pageCursor(raw)).toBe(cursor);
  });

  it("reads the cursor from the page's search params", async () => {
    const ui = await AuditFromSearch({ searchParams: Promise.resolve({ before: "9" }) });
    expect((ui as { props: { before?: number } }).props.before).toBe(9);
  });
});
