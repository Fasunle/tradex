import { render, screen } from "@testing-library/react";

vi.mock("@/components/status/system-status-loader", () => ({
  SystemStatusLoader: () => <p>status card</p>,
}));

import OverviewPage from "./page";

describe("OverviewPage", () => {
  it("renders the heading inside the shell with the status card", () => {
    render(<OverviewPage />);
    expect(screen.getByRole("heading", { name: "Overview" })).toBeInTheDocument();
    expect(screen.getByText("status card")).toBeInTheDocument();
    expect(screen.getByText("PAPER")).toBeInTheDocument();
  });
});
