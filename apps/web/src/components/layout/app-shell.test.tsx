import { render, screen } from "@testing-library/react";

import { AppShell } from "./app-shell";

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
  });

  it("marks the active link and disables unbuilt sections", () => {
    render(<AppShell activeHref="/">x</AppShell>);
    expect(screen.getByRole("link", { name: "Overview" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByText("Bots").closest("[aria-disabled]")).toHaveAttribute("aria-disabled", "true");
    expect(screen.queryByRole("link", { name: /Bots/ })).toBeNull();
  });

  it("does not mark links active on other pages", () => {
    render(<AppShell activeHref="/elsewhere">x</AppShell>);
    expect(screen.getByRole("link", { name: "Overview" })).not.toHaveAttribute("aria-current");
  });
});
