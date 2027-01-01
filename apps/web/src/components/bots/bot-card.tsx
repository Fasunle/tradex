import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import { formatMoney, formatShare, signOf } from "@/lib/format";
import { HealthDot, STATUS } from "@/components/analytics/health";
import { ADVICE, adviceText } from "@/components/analytics/scores";
import type { Bot, BotHealth, BotScore } from "@/lib/server-api";

import { BotControls } from "./bot-controls";

export const MARKETS: Record<string, string> = { crypto: "Crypto", equity: "US stocks", fx: "FX" };
export const AUTONOMY = ["L0 research only", "L1 propose & approve", "L2 auto within limits"] as const;

/** Running / paused / halted / crashed, with a colour. A crash reason wins over the DB status. */
export function statusOf(bot: Pick<Bot, "status" | "crashed" | "losses">): { label: string; tone: string } {
  if (bot.crashed) return { label: "Crashed", tone: "bg-red-500/15 text-red-400" };
  if (bot.losses?.halted) return { label: "Halted: maximum loss", tone: "bg-red-500/15 text-red-400" };
  if (bot.status === "running") return { label: "Running", tone: "bg-emerald-500/15 text-emerald-400" };
  if (bot.status === "halted") return { label: "Halted", tone: "bg-red-500/15 text-red-400" };
  return { label: "Paused", tone: "bg-zinc-500/15 text-zinc-300" };
}

export function toneOf(value: string | null | undefined): string {
  if (value === null || value === undefined) return "";
  return signOf(value) < 0 ? "text-red-400" : "text-emerald-400";
}

function Stat({ label, value, tone = "" }: { label: string; value: string; tone?: string }) {
  return (
    <div className="flex flex-col">
      <dt className="text-xs text-zinc-500">{label}</dt>
      <dd className={`tabular-nums ${tone}`}>{value}</dd>
    </div>
  );
}

/** One bot on the overview (doc 02 §3.9): status, money, positions and its own controls. */
export function BotCard({ bot, health, score }: { bot: Bot; health?: BotHealth | undefined; score?: BotScore | undefined }) {
  const status = statusOf(bot);
  return (
    <article className="flex flex-col gap-4 rounded-lg border border-zinc-800 p-4" aria-label={bot.id}>
      <header className="flex items-start justify-between gap-2">
        <div>
          <Link href={`/bots/${encodeURIComponent(bot.id)}`} className="font-medium hover:underline">
            {bot.id}
          </Link>
          <p className="text-xs text-zinc-400">
            {bot.strategy} · {MARKETS[bot.asset_class] ?? bot.asset_class} · {AUTONOMY[bot.autonomy] ?? `L${bot.autonomy}`}
          </p>
        </div>
        <div className="flex items-center gap-2">
          {health ? <HealthDot status={health.status} /> : null}
          <Badge className={status.tone}>{status.label}</Badge>
        </div>
      </header>
      {bot.crashed ? <p className="text-xs text-red-400">Crash: {bot.crashed}</p> : null}
      {bot.losses?.blocked ? <p className="text-xs text-amber-300">Not trading: {bot.losses.blocked}</p> : null}
      {score?.score ? (
        <p className="text-xs">
          Score <span className="font-medium tabular-nums">{score.score.total}/100</span> ·{" "}
          <span className={ADVICE[score.advice].tone}>{adviceText(score)}</span>
        </p>
      ) : null}
      {health && health.status !== "green" ? (
        <p className={`text-xs ${STATUS[health.status].tone}`}>
          {health.action} {health.reason}
        </p>
      ) : null}
      <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-3">
        <Stat
          label="Allocation used"
          value={`${formatMoney(bot.allocation_used)} of ${formatMoney(bot.allocation)} (${formatShare(bot.allocation_used, bot.allocation)})`}
        />
        <Stat label="Open positions" value={`${bot.open_positions} / ${bot.max_open_positions}`} />
        <Stat label="Unrealized" value={formatMoney(bot.unrealized_pnl, { signed: true })} tone={toneOf(bot.unrealized_pnl)} />
        <Stat label="Realized" value={formatMoney(bot.realized_pnl, { signed: true })} tone={toneOf(bot.realized_pnl)} />
      </dl>
      <BotControls bot={bot} />
    </article>
  );
}
