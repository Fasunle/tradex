import Link from "next/link";
import { connection } from "next/server";
import { EventFeed } from "@/components/live/event-feed";
import { BotScorePanel, scoreOf } from "@/components/analytics/scores";
import { Failed, Section } from "@/components/layout/section";
import { LiveRefresh } from "@/components/live/live-provider";
import { PositionsTable } from "@/components/portfolio/positions-table";
import { Badge } from "@/components/ui/badge";
import {
  loadAnalytics,
  loadBot,
  loadBotFills,
  loadBotProposals,
  loadBots,
  loadHealth,
  loadScores,
  loadStrategies,
} from "@/lib/server-api";

import { AUTONOMY, BotCard, MARKETS, statusOf } from "./bot-card";
import { BotChecks } from "./bot-checks";
import { BotControls } from "./bot-controls";
import { BotSettings, CreateBotForm } from "./bot-forms";
import { BotStats, DecisionsList, FillsTable, OrdersTable } from "./bot-tables";
import { DeleteBot } from "./delete-bot";
import { LossLimitsForm, LossStatus } from "./loss-limits";

/** Async server component: a card per bot, refreshed by live events. */
export async function BotsOverview({
  load = loadBots,
  health = loadHealth,
  scores = loadScores,
}: {
  load?: typeof loadBots;
  health?: typeof loadHealth;
  scores?: typeof loadScores;
}) {
  const [result, h, s] = await Promise.all([load(), health(), scores()]);
  // Health and scores are extra: the cards still render without them if they fail.
  const healthOf = new Map(h.ok ? h.data.bots.map((b) => [b.bot_id, b] as const) : []);
  if (!result.ok) return <Failed what="bots" detail={result.detail} />;
  if (result.data.length === 0) {
    return (
      <p className="text-sm text-zinc-400">
        No bots yet.{" "}
        <Link href="/bots/new" className="underline underline-offset-4">
          Create your first bot
        </Link>
        .
      </p>
    );
  }
  return (
    <>
      <LiveRefresh />
      <div className="grid gap-4 lg:grid-cols-2">
        {result.data.map((bot) => (
          <BotCard key={bot.id} bot={bot} health={healthOf.get(bot.id)} score={s.ok ? scoreOf(s.data, bot.id) : undefined} />
        ))}
      </div>
    </>
  );
}

interface DetailLoaders {
  loadOne?: typeof loadBot;
  loadDecisions?: typeof loadBotProposals;
  loadTrades?: typeof loadBotFills;
  loadStats?: typeof loadAnalytics;
  loadRanking?: typeof loadScores;
}

/** Async server component: one bot's positions, orders, trades, decisions and numbers. */
export async function BotDetail({
  id,
  loadOne = loadBot,
  loadDecisions = loadBotProposals,
  loadTrades = loadBotFills,
  loadStats = loadAnalytics,
  loadRanking = loadScores,
}: DetailLoaders & { id: string }) {
  await connection(); // "time in trade" reads the clock per request
  const [bot, decisions, trades, stats, scores] = await Promise.all([
    loadOne(id),
    loadDecisions(id),
    loadTrades(id),
    loadStats(),
    loadRanking(),
  ]);
  if (!bot.ok) {
    if (bot.status === 404) {
      return (
        <p className="text-sm text-zinc-400">
          No bot called {id}.{" "}
          <Link href="/bots" className="underline underline-offset-4">
            All bots
          </Link>
        </p>
      );
    }
    return <Failed what="the bot" detail={bot.detail} />;
  }
  const b = bot.data;
  const status = statusOf(b);
  const score = scores.ok ? scoreOf(scores.data, b.id) : undefined;
  return (
    <div className="flex flex-col gap-8">
      <LiveRefresh botId={b.id} />
      <header className="flex flex-col gap-2">
        <div className="flex items-center gap-3">
          <h1 className="text-2xl font-semibold tracking-tight">{b.id}</h1>
          <Badge className={status.tone}>{status.label}</Badge>
        </div>
        <p className="text-sm text-zinc-400">
          {b.strategy} · {MARKETS[b.asset_class] ?? b.asset_class} · {AUTONOMY[b.autonomy] ?? `L${b.autonomy}`}
        </p>
        {b.crashed ? <p className="text-sm text-red-400">Crash: {b.crashed}</p> : null}
        {b.losses?.blocked ? <p className="text-sm text-amber-300">Not trading: {b.losses.blocked}</p> : null}
        <BotControls bot={b} />
      </header>
      <Section title="Check that it works">
        <BotChecks bot={b} now={new Date()} />
      </Section>
      <Section title="Open positions">
        <PositionsTable positions={b.positions} context={{ now: new Date() }} showBot={false} />
      </Section>
      <Section title="Score">
        {score ? <BotScorePanel bot={score} /> : <Failed what="the score" detail={scores.ok ? "this bot isn't in it yet" : scores.detail} />}
      </Section>
      <Section title="Performance">
        {stats.ok ? <BotStats stats={stats.data.find((s) => s.bot_id === b.id)} /> : <Failed what="analytics" detail={stats.detail} />}
      </Section>
      <div className="grid gap-8 xl:grid-cols-2">
        <Section title="Decisions">
          {decisions.ok ? <DecisionsList proposals={decisions.data} /> : <Failed what="decisions" detail={decisions.detail} />}
        </Section>
        <EventFeed botId={b.id} />
      </div>
      <Section title="Recent orders">
        <OrdersTable orders={b.recent_orders} />
      </Section>
      <Section title="Trade history">
        {trades.ok ? <FillsTable fills={trades.data} /> : <Failed what="trades" detail={trades.detail} />}
      </Section>
      <Section title="Loss limits">
        <div className="flex flex-col gap-6">
          <LossStatus losses={b.losses} />
          <LossLimitsForm bot={b} />
        </div>
      </Section>
      <Section title="Settings">
        <BotSettings bot={b} />
      </Section>
      <Section title="Danger zone">
        {/* Without the decisions we can't tell if a proposal is pending; the engine still checks. */}
        <DeleteBot bot={b} proposals={decisions.ok ? decisions.data : []} />
      </Section>
    </div>
  );
}

/** Async server component: the `[id]` param into `BotDetail`. */
export async function BotFromParams({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <BotDetail id={decodeURIComponent(id)} />;
}

/** Async server component: the create form with the engine's strategies. */
export async function NewBot({ load = loadStrategies }: { load?: typeof loadStrategies }) {
  const result = await load();
  if (!result.ok) return <Failed what="strategies" detail={result.detail} />;
  return <CreateBotForm strategies={result.data} />;
}
