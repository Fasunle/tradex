/**
 * Server-side data loading for pages (spec 011). Forwards your session cookie to the API and
 * never caches: every page shows the engine's latest state. A 401 sends you to the login page.
 */
import { createServerClient, errorDetail, type TradexClient, type components } from "@tradex/api-client";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { apiBaseUrl } from "./env";

type Schemas = components["schemas"];
export type Portfolio = Schemas["PortfolioOut"];
export type History = Schemas["PortfolioHistoryOut"];
export type Proposal = Schemas["ProposalOut"];
export type Report = Schemas["ReportDetailOut"];
export type Goals = Schemas["GoalsOut"];
export type HistoryRange = "1w" | "1m" | "3m" | "1y" | "all";

export type Loaded<T> = { ok: true; data: T } | { ok: false; status: number; detail: string };

const noStore: typeof fetch = (input, init) => fetch(input, { ...init, cache: "no-store" });

/** An API client carrying this request's cookies. */
export async function requestApi(fetchImpl: typeof fetch = noStore): Promise<TradexClient> {
  const jar = await cookies();
  return createServerClient({ baseUrl: apiBaseUrl(), cookie: jar.toString(), fetch: fetchImpl });
}

async function load<T>(
  call: (api: TradexClient) => Promise<{ data?: T; error?: unknown; response: Response }>,
  api?: TradexClient,
): Promise<Loaded<T>> {
  const sent = await call(api ?? (await requestApi()));
  if (sent.response.status === 401) redirect("/login");
  if (sent.data !== undefined && sent.response.ok) return { ok: true, data: sent.data };
  return { ok: false, status: sent.response.status, detail: errorDetail(sent.error) };
}

export const loadPortfolio = (api?: TradexClient) => load((c) => c.GET("/portfolio"), api);

export const loadHistory = (range: HistoryRange, api?: TradexClient) =>
  load((c) => c.GET("/portfolio/history", { params: { query: { range } } }), api);

export const loadProposals = (api?: TradexClient) =>
  load((c) => c.GET("/proposals", { params: { query: { limit: 100 } } }), api);

export const loadReport = (id: string, api?: TradexClient) =>
  load((c) => c.GET("/research/reports/{report_id}", { params: { path: { report_id: id } } }), api);

export const loadGoals = (api?: TradexClient) => load((c) => c.GET("/goals"), api);
