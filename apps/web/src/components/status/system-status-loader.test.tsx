import { render, screen } from "@testing-library/react";

import { SystemStatusLoader } from "./system-status-loader";

describe("SystemStatusLoader", () => {
  it("renders whatever the loader returns", async () => {
    const ui = await SystemStatusLoader({
      load: async () => ({ kind: "unreachable", message: "offline" }),
    });
    render(ui);
    expect(screen.getByText("offline")).toBeInTheDocument();
  });
});
