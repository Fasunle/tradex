import { render, screen } from "@testing-library/react";

vi.mock("next/navigation", () => ({ useRouter: () => ({ replace: vi.fn(), refresh: vi.fn() }) }));
vi.mock("@/components/status/system-status-loader", () => ({
  SystemStatusLoader: () => <p>status card</p>,
}));
vi.mock("@/components/capital/funding-notice", () => ({ FundingNotice: () => null }));
vi.mock("@/components/portfolio/overview-sections", () => ({
  PortfolioSection: () => <p>portfolio section</p>,
  HistorySection: () => <p>history section</p>,
}));

import OverviewPage from "./page";

describe("OverviewPage", () => {
  it("renders the heading inside the shell with its sections", () => {
    render(<OverviewPage />);
    expect(screen.getByRole("heading", { name: "Overview" })).toBeInTheDocument();
    expect(screen.getByText("portfolio section")).toBeInTheDocument();
    expect(screen.getByText("history section")).toBeInTheDocument();
    expect(screen.getByText("status card")).toBeInTheDocument();
    expect(screen.getByText("PAPER")).toBeInTheDocument();
  });
});
