import { render, screen } from "@testing-library/react";

import { SystemStatusCard } from "./system-status";

describe("SystemStatusCard", () => {
  it("shows each check when healthy", () => {
    render(<SystemStatusCard status={{ kind: "ok", checks: { database: true, redis: true } }} />);
    expect(screen.getByText("All systems operational")).toBeInTheDocument();
    expect(screen.getAllByText("up")).toHaveLength(2);
  });

  it("shows failing checks when degraded", () => {
    render(<SystemStatusCard status={{ kind: "degraded", checks: { database: true, redis: false } }} />);
    expect(screen.getByText(/Degraded/)).toBeInTheDocument();
    expect(screen.getByText("down")).toBeInTheDocument();
  });

  it("shows the error when the API is unreachable", () => {
    render(<SystemStatusCard status={{ kind: "unreachable", message: "fetch failed" }} />);
    expect(screen.getByText("API unreachable")).toBeInTheDocument();
    expect(screen.getByText("fetch failed")).toBeInTheDocument();
  });
});
