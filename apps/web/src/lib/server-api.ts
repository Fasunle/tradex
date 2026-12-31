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

export type Bot = Schemas["BotOut"];
export type BotDetail = Schemas["BotDetailOut"];
export type Fill = Schemas["FillOut"];
export type Order = Schemas["OrderOut"];
export type BotAnalytics = Schemas["BotAnalyticsOut"];

export const loadBots = (api?: TradexClient) => load((c) => c.GET("/bots"), api);

export const loadBot = (id: string, api?: TradexClient) =>
  load((c) => c.GET("/bots/{bot_id}", { params: { path: { bot_id: id } } }), api);

export const loadStrategies = (api?: TradexClient) => load((c) => c.GET("/bots/strategies"), api);

export const loadBotProposals = (id: string, api?: TradexClient) =>
  load((c) => c.GET("/proposals", { params: { query: { bot_id: id, limit: 50 } } }), api);

export const loadBotFills = (id: string, api?: TradexClient) =>
  load((c) => c.GET("/fills", { params: { query: { bot_id: id, limit: 100 } } }), api);

export const loadAnalytics = (api?: TradexClient) => load((c) => c.GET("/analytics/bots"), api);

export type Capital = Schemas["CapitalOut"];
export type LedgerEntry = Schemas["LedgerEntryOut"];
export type Transfer = Schemas["TransferOut"];
export type ReportSummary = Schemas["ReportOut"];
export type Scorecard = Schemas["ScorecardOut"];
export type AuditEntry = Schemas["AuditEntryOut"];

export const loadCapital = (api?: TradexClient) => load((c) => c.GET("/capital"), api);

export const loadTransfers = (api?: TradexClient) =>
  load((c) => c.GET("/capital/transfers", { params: { query: { limit: 50 } } }), api);

/** Sweeps into the vault: one leg per sweep (the vault side). */
export const loadSweeps = (api?: TradexClient) =>
  load((c) => c.GET("/capital/ledger", { params: { query: { entry_type: "sweep", bucket: "vault", limit: 50 } } }), api);

export const loadReports = (api?: TradexClient) =>
  load((c) => c.GET("/research/reports", { params: { query: { limit: 100 } } }), api);

export const loadScorecard = (api?: TradexClient) => load((c) => c.GET("/research/scorecard"), api);

export const loadAudit = (before: number | undefined, api?: TradexClient) =>
  load((c) => c.GET("/audit", { params: { query: before ? { before, limit: 50 } : { limit: 50 } } }), api);

export type Health = Schemas["PortfolioHealthOut"];
export type BotHealth = Schemas["BotHealthOut"];
export type BacktestSummary = Schemas["BacktestSummaryOut"];
export type Backtest = Schemas["BacktestOut"];

export const loadHealth = (api?: TradexClient) => load((c) => c.GET("/analytics/health"), api);

export type Scores = Schemas["ScoresOut"];
export type Score = Schemas["ScoreOut"];
export type BotScore = Schemas["BotScoreOut"];
export type StrategyScore = Schemas["StrategyScoreOut"];

export const loadScores = (api?: TradexClient) => load((c) => c.GET("/analytics/scores"), api);

export type Journal = Schemas["JournalOut"];
export type JournalTrade = Schemas["JournalTradeOut"];
export type MissedTrade = Schemas["MissedTradeOut"];
export interface JournalFilters {
  bot?: string | undefined;
  result?: JournalTrade["result"] | undefined;
}

export const loadJournal = ({ bot, result }: JournalFilters, api?: TradexClient) =>
  load((c) => c.GET("/journal", { params: { query: { ...(bot ? { bot } : {}), ...(result ? { result } : {}) } } }), api);

export const loadBacktests = (api?: TradexClient) => load((c) => c.GET("/backtests"), api);

export const loadBacktest = (strategy: string, api?: TradexClient) =>
  load((c) => c.GET("/backtests/{strategy}", { params: { path: { strategy } } }), api);

export type AnalyticsReport = Schemas["AnalyticsOut"];
export interface AnalyticsFilters {
  range: "1m" | "3m" | "1y" | "all";
  bot?: string | undefined;
  market?: "crypto" | "equity" | "fx" | undefined;
}

export const loadMetrics = ({ range, bot, market }: AnalyticsFilters, api?: TradexClient) =>
  load((c) => c.GET("/analytics", { params: { query: { range, ...(bot ? { bot } : {}), ...(market ? { market } : {}) } } }), api);

export const loadCryptoSymbols = (api?: TradexClient) => load((c) => c.GET("/market/crypto"), api);

/** Recent fills (all bots) for the chart's entry and exit markers. */
export const loadRecentFills = (api?: TradexClient) =>
  load((c) => c.GET("/fills", { params: { query: { limit: 500 } } }), api);
