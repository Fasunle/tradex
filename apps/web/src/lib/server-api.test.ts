import { createServerClient } from "@tradex/api-client";
import { beforeEach, describe, expect, it, vi } from "vitest";

const redirect = vi.fn((to: string) => {
  throw new Error(`redirect:${to}`);
});
vi.mock("next/navigation", () => ({ redirect: (to: string) => redirect(to) }));
vi.mock("next/headers", () => ({
  cookies: async () => ({ toString: () => "tradex_session=abc" }),
}));

const {
  loadAnalytics,
  loadAudit,
  loadBacktest,
  loadBacktests,
  loadBot,
  loadBotFills,
  loadBotProposals,
  loadBots,
  loadCapital,
  loadCryptoSymbols,
  loadGoals,
  loadHealth,
  loadJournal,
  loadScores,
  loadHistory,
  loadMetrics,
  loadPortfolio,
  loadProposals,
  loadRecentFills,
  loadReport,
  loadReports,
  loadScorecard,
  loadStrategies,
  loadSweeps,
  loadTransfers,
  requestApi,
} = await import("./server-api");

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

  it("load the bots pages' data", async () => {
    const seen: string[] = [];
    const c = api(200, [], seen);
    await loadBots(c);
    await loadBot("eq 1", c);
    await loadStrategies(c);
    await loadBotProposals("eq-1", c);
    await loadBotFills("eq-1", c);
    await loadAnalytics(c);
    expect(seen.map((s) => s.split(" ")[1])).toEqual([
      "http://api.test/bots",
      "http://api.test/bots/eq%201",
      "http://api.test/bots/strategies",
      "http://api.test/proposals?bot_id=eq-1&limit=50",
      "http://api.test/fills?bot_id=eq-1&limit=100",
      "http://api.test/analytics/bots",
    ]);
  });

  it("load the capital, research and audit pages' data", async () => {
    const seen: string[] = [];
    const c = api(200, [], seen);
    await loadCapital(c);
    await loadTransfers(c);
    await loadSweeps(c);
    await loadReports(c);
    await loadScorecard(c);
    await loadAudit(undefined, c);
    await loadAudit(51, c);
    expect(seen.map((s) => s.split(" ")[1])).toEqual([
      "http://api.test/capital",
      "http://api.test/capital/transfers?limit=50",
      "http://api.test/capital/ledger?entry_type=sweep&bucket=vault&limit=50",
      "http://api.test/research/reports?limit=100",
      "http://api.test/research/scorecard",
      "http://api.test/audit?limit=50",
      "http://api.test/audit?before=51&limit=50",
    ]);
  });

  it("load the analytics and backtest pages' data", async () => {
    const seen: string[] = [];
    const c = api(200, [], seen);
    await loadHealth(c);
    await loadScores(c);
    await loadJournal({}, c);
    await loadJournal({ bot: "b1", result: "lost" }, c);
    await loadBacktests(c);
    await loadBacktest("trend_rotation", c);
    await loadMetrics({ range: "all" }, c);
    await loadMetrics({ range: "1m", bot: "a", market: "crypto" }, c);
    await loadCryptoSymbols(c);
    await loadRecentFills(c);
    expect(seen.map((s) => s.split(" ")[1])).toEqual([
      "http://api.test/analytics/health",
      "http://api.test/analytics/scores",
      "http://api.test/journal",
      "http://api.test/journal?bot=b1&result=lost",
      "http://api.test/backtests",
      "http://api.test/backtests/trend_rotation",
      "http://api.test/analytics?range=all",
      "http://api.test/analytics?range=1m&bot=a&market=crypto",
      "http://api.test/market/crypto",
      "http://api.test/fills?limit=500",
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
