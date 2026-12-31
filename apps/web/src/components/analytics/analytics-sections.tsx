import { Failed, Section } from "@/components/layout/section";
import { LiveRefresh } from "@/components/live/live-provider";
import { GoalProgress } from "@/components/portfolio/goal-progress";
import { type AnalyticsFilters, loadBots, loadHealth, loadHistory, loadMetrics, loadScores } from "@/lib/server-api";

import { HealthTable, LimitsCards } from "./health";
import {
  AnalyticsFilterForm,
  Attribution,
  CorrelationTable,
  ExecutionGrid,
  ExposureBars,
  MonthlyHeatmap,
  ReturnsGrid,
  RollingSharpe,
  TradeQualityGrid,
} from "./metrics";
import { BotRanking, StrategyRanking } from "./scores";

interface Loaders {
  health?: typeof loadHealth;
  history?: typeof loadHistory;
}

/** Async server component: health per bot and market, your limits and goal progress. */
export async function HealthSection({ health = loadHealth, history = loadHistory }: Loaders) {
  const [h, hist] = await Promise.all([health(), history("all")]);
  return (
    <div className="flex flex-col gap-8">
      <LiveRefresh kinds={["state_published"]} delayMs={5000} />
      {h.ok ? (
        <>
          <Section title="Limits">
            <LimitsCards health={h.data} />
          </Section>
          <Section title="Health">
            <HealthTable health={h.data} />
          </Section>
        </>
      ) : (
        <Failed what="health" detail={h.detail} />
      )}
      <Section title="Goal progress">
        {hist.ok ? <GoalProgress progress={hist.data.goal_progress} /> : <Failed what="goal progress" detail={hist.detail} />}
      </Section>
    </div>
  );
}

/** Async server component: bots and strategies ranked by profit for the risk taken (spec 017). */
export async function ScoresSection({ scores = loadScores }: { scores?: typeof loadScores }) {
  const s = await scores();
  if (!s.ok) return <Failed what="scores" detail={s.detail} />;
  return (
    <div className="flex flex-col gap-8">
      <Section title="Bot scores">
        <BotRanking bots={s.data.bots} />
      </Section>
      <Section title="Strategy ratings">
        <StrategyRanking strategies={s.data.strategies} />
      </Section>
    </div>
  );
}

interface MetricsLoaders {
  metrics?: typeof loadMetrics;
  bots?: typeof loadBots;
}

/** Async server component: performance metrics and charts for the chosen bot, market and range. */
export async function MetricsSection({ filters, metrics = loadMetrics, bots = loadBots }: { filters: AnalyticsFilters } & MetricsLoaders) {
  const [m, b] = await Promise.all([metrics(filters), bots()]);
  const names = b.ok ? b.data.map((x) => x.id) : [];
  return (
    <div className="flex flex-col gap-8">
      <AnalyticsFilterForm filters={filters} bots={names} />
      {m.ok ? (
        <>
          <Section title="Returns">
            <ReturnsGrid report={m.data} />
          </Section>
          <Section title="Trade quality">
            <TradeQualityGrid report={m.data} />
          </Section>
          <Section title="Execution">
            <ExecutionGrid report={m.data} />
          </Section>
          <Section title="Attribution">
            <Attribution report={m.data} />
          </Section>
          <div className="grid gap-8 xl:grid-cols-2">
            <Section title="Monthly returns">
              <MonthlyHeatmap months={m.data.monthly} />
            </Section>
            <Section title="Rolling Sharpe (30 days)">
              <RollingSharpe points={m.data.rolling_sharpe} />
            </Section>
            <Section title="Exposure by market">
              <ExposureBars exposure={m.data.exposure} />
            </Section>
            <Section title="Strategy correlation">
              <CorrelationTable correlation={m.data.correlation} />
            </Section>
          </div>
          <p className="text-xs text-zinc-500">
            Not yet: MAE/MFE (needs intraday prices per trade), R-multiples (needs the stop at entry per trade) and the
            research-overlay counterfactual (needs prices for vetoed trades).
          </p>
        </>
      ) : (
        <Failed what="analytics" detail={m.detail} />
      )}
    </div>
  );
}

type Search = Record<string, string | string[] | undefined>;

const first = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v);
const BOT_ID = /^[A-Za-z0-9_.-]{1,80}$/; // the API's bot id pattern

/** `?range=&bot=&market=` from the URL; anything unexpected falls back to "all". */
export function parseFilters(search: Search): AnalyticsFilters {
  const range = first(search.range);
  const bot = first(search.bot);
  const market = first(search.market);
  return {
    range: range === "1m" || range === "3m" || range === "1y" ? range : "all",
    bot: bot && BOT_ID.test(bot) ? bot : undefined,
    market: market === "crypto" || market === "equity" || market === "fx" ? market : undefined,
  };
}

/** Async server component: the URL's filters into the metrics. */
export async function MetricsFromSearch({ searchParams }: { searchParams: Promise<Search> }) {
  return <MetricsSection filters={parseFilters(await searchParams)} />;
}
