import { createServerClient } from "@tradex/api-client";
import { beforeEach, describe, expect, it, vi } from "vitest";

const redirect = vi.fn((to: string) => {
  throw new Error(`redirect:${to}`);
});
vi.mock("next/navigation", () => ({ redirect: (to: string) => redirect(to) }));
vi.mock("next/headers", () => ({
  cookies: async () => ({ toString: () => "tradex_session=abc" }),
}));

const { loadGoals, loadHistory, loadPortfolio, loadProposals, loadReport, requestApi } = await import(
  "./server-api"
);

function api(status: number, body: unknown, seen: string[] = []) {
  return createServerClient({
    baseUrl: "http://api.test",
    fetch: async (input) => {
      const req = input as Request;
      seen.push(`${req.method} ${req.url} cookie=${req.headers.get("cookie") ?? ""}`);
      return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
    },
  });
}

beforeEach(() => {
  redirect.mockClear();
});

describe("server loaders", () => {
  it("return data on success and call the right endpoints", async () => {
    const seen: string[] = [];
    const c = api(200, { ok: 1 }, seen);
    await expect(loadPortfolio(c)).resolves.toEqual({ ok: true, data: { ok: 1 } });
    await loadHistory("1m", c);
    await loadProposals(c);
    await loadReport("r-1", c);
    await loadGoals(c);
    expect(seen.map((s) => s.split(" ")[1])).toEqual([
      "http://api.test/portfolio",
      "http://api.test/portfolio/history?range=1m",
      "http://api.test/proposals?limit=100",
      "http://api.test/research/reports/r-1",
      "http://api.test/goals",
    ]);
  });

  it("turn API errors into a status to show", async () => {
    await expect(loadPortfolio(api(503, { detail: "engine hasn't published" }))).resolves.toEqual({
      ok: false,
      status: 503,
      detail: "engine hasn't published",
    });
  });

  it("send you to login when the session is gone", async () => {
    await expect(loadGoals(api(401, { detail: "not signed in" }))).rejects.toThrow("redirect:/login");
    expect(redirect).toHaveBeenCalledWith("/login");
  });

  it("forward this request's cookies by default", async () => {
    const seen: string[] = [];
    const fetchImpl: typeof fetch = async (input) => {
      seen.push((input as Request).headers.get("cookie") ?? "");
      return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
    };
    const client = await requestApi(fetchImpl);
    await client.GET("/goals");
    expect(seen).toEqual(["tradex_session=abc"]);
  });
});
