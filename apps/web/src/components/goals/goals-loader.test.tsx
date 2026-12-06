import { render, screen } from "@testing-library/react";

import { ReauthProvider } from "@/components/auth/reauth-provider";
import { goals } from "@/test/fixtures";

import { GoalsLoader } from "./goals-loader";

describe("GoalsLoader", () => {
  it("loads the wizard with your goals", async () => {
    render(<ReauthProvider>{await GoalsLoader({ load: async () => ({ ok: true, data: goals() }) })}</ReauthProvider>);
    expect(screen.getByLabelText("Starting capital (USD)")).toBeInTheDocument();
  });

  it("explains a failure", async () => {
    render(await GoalsLoader({ load: async () => ({ ok: false, status: 500, detail: "down" }) }));
    expect(screen.getByText(/Couldn't load your goals: down/)).toBeInTheDocument();
  });
});
