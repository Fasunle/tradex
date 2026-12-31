import { render, screen } from "@testing-library/react";

import { AppShell } from "./app-shell";
import { Sidebar } from "./sidebar";

vi.mock("next/navigation", () => ({ useRouter: () => ({ replace: vi.fn(), refresh: vi.fn() }) }));

describe("AppShell", () => {
  it("renders brand, paper badge, navigation and content", () => {
    render(
      <AppShell>
        <p>content</p>
      </AppShell>,
    );
    expect(screen.getByText("Tradex")).toBeInTheDocument();
    expect(screen.getByText("PAPER")).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Main" })).toBeInTheDocument();
    expect(screen.getByText("content")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Halt" })).toBeInTheDocument(); // kill switch on every page
  });

  it("opens one same-origin live connection for the page", () => {
    const sockets = (WebSocket as unknown as { instances: { url: string }[] }).instances; // test/setup.ts
    const before = sockets.length;
    render(<AppShell>x</AppShell>);
    expect(sockets).toHaveLength(before + 1);
    expect(sockets.at(-1)?.url).toBe("ws://localhost:3000/api/ws/events");
  });

  it("marks the active link; every Day 12 section is built", () => {
    render(<AppShell activeHref="/">x</AppShell>);
    expect(screen.getByRole("link", { name: "Overview" })).toHaveAttribute("aria-current", "page");
    for (const [name, href] of [
      ["Bots", "/bots"],
      ["Crypto", "/crypto"],
      ["Analytics", "/analytics"],
      ["Journal", "/journal"],
      ["Backtests", "/backtests"],
    ] as const) {
      expect(screen.getByRole("link", { name })).toHaveAttribute("href", href);
    }
    expect(document.querySelector("[aria-disabled]")).toBeNull();
  });

  it("shows a section that isn't built yet as disabled, with when it lands", () => {
    render(<Sidebar items={[{ label: "FX", href: "/fx", availableFrom: "Week 3" }]} activeHref="/" />);
    expect(screen.getByText("FX").closest("[aria-disabled]")).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByText("Week 3")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /FX/ })).toBeNull();
  });

  it("does not mark links active on other pages", () => {
    render(<AppShell activeHref="/elsewhere">x</AppShell>);
    expect(screen.getByRole("link", { name: "Overview" })).not.toHaveAttribute("aria-current");
  });
});
