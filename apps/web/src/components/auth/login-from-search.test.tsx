import { render, screen } from "@testing-library/react";

import { LoginFromSearch } from "./login-from-search";

vi.mock("next/navigation", () => ({ useRouter: () => ({ replace: vi.fn(), refresh: vi.fn() }) }));

describe("LoginFromSearch", () => {
  it("passes a single next path to the form", async () => {
    render(await LoginFromSearch({ searchParams: Promise.resolve({ next: "/proposals" }) }));
    expect(screen.getByLabelText("Authenticator code")).toBeInTheDocument();
  });

  it("ignores a repeated next parameter", async () => {
    render(await LoginFromSearch({ searchParams: Promise.resolve({ next: ["/a", "/b"] }) }));
    expect(screen.getByLabelText("Username")).toBeInTheDocument();
  });
});
