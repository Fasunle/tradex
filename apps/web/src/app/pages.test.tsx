import { render, screen } from "@testing-library/react";

import { GoalsLoader } from "@/components/goals/goals-loader";

vi.mock("next/navigation", () => ({ useRouter: () => ({ replace: vi.fn(), refresh: vi.fn() }) }));
vi.mock("@/components/proposals/proposal-sections", () => ({
  ProposalInbox: () => <p>inbox</p>,
  ProposalFromParams: () => <p>detail</p>,
}));
vi.mock("@/components/goals/goals-loader", () => ({ GoalsLoader: vi.fn(() => <p>wizard</p>) }));
vi.mock("@/components/auth/login-from-search", () => ({ LoginFromSearch: () => <p>login form</p> }));

import LoginPage from "./login/page";
import ProposalPage from "./proposals/[id]/page";
import ProposalsPage from "./proposals/page";
import GoalsPage from "./settings/goals/page";

describe("pages frame their sections", () => {
  it("login", () => {
    render(<LoginPage searchParams={Promise.resolve({})} />);
    expect(screen.getByRole("heading", { name: "Tradex" })).toBeInTheDocument();
    expect(screen.getByText("login form")).toBeInTheDocument();
  });

  it("proposals", () => {
    render(<ProposalsPage />);
    expect(screen.getByText("inbox")).toBeInTheDocument();
    render(<ProposalPage params={Promise.resolve({ id: "p1" })} />);
    expect(screen.getByText("detail")).toBeInTheDocument();
  });

  it("goals", () => {
    render(<GoalsPage />);
    expect(screen.getByText("wizard")).toBeInTheDocument();
    expect(GoalsLoader).toHaveBeenCalled();
  });
});
