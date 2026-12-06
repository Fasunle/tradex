import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { fakeApi } from "@/test/fake-api";

import { LoginForm } from "./login-form";
import { ReauthProvider, useAskCode, type AskCode } from "./reauth-provider";
import { SignOutButton } from "./sign-out-button";

const router = { replace: vi.fn(), refresh: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

beforeEach(() => {
  router.replace.mockClear();
  router.refresh.mockClear();
});

function fillAndSubmit() {
  fireEvent.change(screen.getByLabelText("Username"), { target: { value: "me" } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: "a long password" } });
  fireEvent.change(screen.getByLabelText("Authenticator code"), { target: { value: "123456" } });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
}

describe("LoginForm", () => {
  it("signs in and goes back to where you were going", async () => {
    const { api, calls } = fakeApi({ "POST /auth/login": { status: 200, body: { username: "me" } } });
    render(<LoginForm api={api} next="/proposals" />);
    fillAndSubmit();
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/proposals"));
    expect(calls[0]?.body).toEqual({ username: "me", password: "a long password", code: "123456" });
    expect(router.refresh).toHaveBeenCalled();
  });

  it("never follows an off-site next link", async () => {
    const { api } = fakeApi({ "POST /auth/login": { status: 200, body: {} } });
    render(<LoginForm api={api} next="https://evil.example" />);
    fillAndSubmit();
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/"));
  });

  it.each([
    [401, /Wrong username, password or code/],
    [423, /locked for up to 15 minutes/],
    [429, /Wait a minute/],
    [503, /isn't configured/],
    [422, /Check the fields/],
  ])("explains a %s without saying which field was wrong", async (status, message) => {
    const { api } = fakeApi({ "POST /auth/login": { status, body: { detail: "x" } } });
    render(<LoginForm api={api} />);
    fillAndSubmit();
    expect(await screen.findByRole("alert")).toHaveTextContent(message);
    expect(router.replace).not.toHaveBeenCalled();
  });
});

describe("SignOutButton", () => {
  it("logs out with the CSRF token and goes to login", async () => {
    const { api, calls } = fakeApi({ "POST /auth/logout": { status: 204 } });
    render(<SignOutButton api={api} />);
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/login"));
    expect(calls[0]?.headers.get("X-CSRF-Token")).toBe("csrf-1");
  });
});

describe("ReauthProvider", () => {
  let ask: AskCode = async () => null;
  function Grab() {
    ask = useAskCode();
    return null;
  }

  it("asks for a code and resolves with it", async () => {
    render(
      <ReauthProvider>
        <Grab />
      </ReauthProvider>,
    );
    let answer: Promise<string | null> = Promise.resolve(null);
    act(() => {
      answer = ask(null);
    });
    fireEvent.change(await screen.findByLabelText("Code"), { target: { value: "654321" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await expect(answer).resolves.toBe("654321");
    await waitFor(() => expect(screen.queryByLabelText("Code")).toBeNull());
  });

  it("says when the last code failed, and resolves null on cancel", async () => {
    render(
      <ReauthProvider>
        <Grab />
      </ReauthProvider>,
    );
    let answer: Promise<string | null> = Promise.resolve("x");
    act(() => {
      answer = ask("re-authentication failed");
    });
    expect(await screen.findByRole("alert")).toHaveTextContent(/didn't work/);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await expect(answer).resolves.toBeNull();
  });

  it("must be used inside the provider", () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    expect(() => render(<Grab />)).toThrow(/inside <ReauthProvider>/);
    spy.mockRestore();
  });
});
