import Link from "next/link";

import { toneOf } from "@/components/bots/bot-card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatMoney, formatPct } from "@/lib/format";
import type { BotScore, Score, Scores, StrategyScore } from "@/lib/server-api";

/** What to do with a bot's funds (spec 017). Advice only: nothing applies it. */
export const ADVICE: Record<BotScore["advice"], { label: string; tone: string }> = {
  raise: { label: "Can take more", tone: "text-emerald-400" },
  keep: { label: "Keep", tone: "text-zinc-200" },
  reduce: { label: "Reduce", tone: "text-amber-300" },
  close: { label: "Close", tone: "text-red-400" },
  too_early: { label: "Too early", tone: "text-zinc-400" },
};

const RATING: Record<StrategyScore["rating"], { label: string; tone: string }> = {
  good: { label: "Good", tone: "text-emerald-400" },
  fair: { label: "Fair", tone: "text-amber-300" },
  poor: { label: "Poor", tone: "text-red-400" },
  unrated: { label: "Not rated", tone: "text-zinc-400" },
};

const PARTS: { key: "risk_return" | "drawdown" | "trade_quality" | "reliability"; label: string; of: number }[] = [
  { key: "risk_return", label: "Profit for the risk taken", of: 40 },
  { key: "drawdown", label: "Small falls from the peak", of: 20 },
  { key: "trade_quality", label: "Money won per $1 lost", of: 20 },
  { key: "reliability", label: "Not just luck", of: 20 },
];

const points = (score: Score | null) => (score ? `${score.total}/100` : "—");
const plural = (n: number, what: string) => `${n} ${what}${n === 1 ? "" : "s"}`;

/** "Reduce to $50.00", or just the label when no amount goes with it. */
export function adviceText(bot: BotScore): string {
  const { label } = ADVICE[bot.advice];
  const amount = bot.advice === "raise" || bot.advice === "reduce" ? bot.suggested_allocation : null;
  if (amount === null) return label;
  return `${label}: ${bot.advice === "raise" ? "up to" : "to"} ${formatMoney(amount)}`;
}

/** One bot's score, the points behind it and what to do about its funds. */
export function BotScorePanel({ bot }: { bot: BotScore }) {
  return (
    <div className="flex flex-col gap-3 text-sm">
      <p>
        <span className="text-2xl font-semibold tabular-nums">{points(bot.score)}</span>{" "}
        <span className={ADVICE[bot.advice].tone}>{adviceText(bot)}</span>
      </p>
      <p className="text-zinc-400">{bot.reason}</p>
      {bot.score ? <ScoreParts score={bot.score} /> : null}
      <p className="text-xs text-zinc-500">
        Advice only. Change its funds under Settings, or close it with Pause, Flatten and Delete.{" "}
        <Link href={`/analytics?bot=${encodeURIComponent(bot.bot_id)}`} className="underline underline-offset-4">
          All its analytics
        </Link>
      </p>
    </div>
  );
}

function ScoreParts({ score }: { score: Score }) {
  return (
    <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
      {PARTS.map(({ key, label, of }) => (
        <div key={key} className="flex flex-col">
          <dt className="text-xs text-zinc-500">{label}</dt>
          <dd className="tabular-nums">
            {score[key]} of {of}
          </dd>
        </div>
      ))}
    </dl>
  );
}

/** Every bot, best first (the API's order). */
export function BotRanking({ bots }: { bots: readonly BotScore[] }) {
  if (bots.length === 0) return <p className="text-sm text-zinc-400">No bots yet.</p>;
  return (
    <div className="flex flex-col gap-3">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Bot</TableHead>
            <TableHead className="text-right">Score</TableHead>
            <TableHead className="text-right">Realized P&amp;L</TableHead>
            <TableHead className="text-right">Return / largest fall</TableHead>
            <TableHead className="text-right">Funds</TableHead>
            <TableHead>Suggestion</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {bots.map((b) => (
            <TableRow key={b.bot_id}>
              <TableCell>
                <Link href={`/bots/${encodeURIComponent(b.bot_id)}`} className="font-medium hover:underline">
                  {b.bot_id}
                </Link>
                <p className="text-xs text-zinc-500">{b.strategy}</p>
              </TableCell>
              <TableCell className="text-right font-medium tabular-nums">{points(b.score)}</TableCell>
              <TableCell className={`text-right tabular-nums ${toneOf(b.realized_pnl)}`}>
                {formatMoney(b.realized_pnl, { signed: true })}
                <span className="block text-xs text-zinc-500">{plural(b.trades, "trade")}</span>
              </TableCell>
              <TableCell className="text-right tabular-nums">
                {formatPct(b.total_return, 1, { signed: true })} / {formatPct(b.max_drawdown, 1)}
                <span className="block text-xs text-zinc-500">{plural(b.days, "day")}</span>
              </TableCell>
              <TableCell className="text-right tabular-nums">{formatMoney(b.allocation)}</TableCell>
              <TableCell className="max-w-sm whitespace-normal">
                <p className={ADVICE[b.advice].tone}>{adviceText(b)}</p>
                <p className="text-xs text-zinc-500">{b.reason}</p>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      <p className="text-xs text-zinc-500">
        The score rewards profit for the risk taken, after fees: a calm winner beats a wild one. You decide: nothing here
        moves funds or closes a bot.
      </p>
    </div>
  );
}

/** Every strategy, best first: its backtest and all bots that ever used it. */
export function StrategyRanking({ strategies }: { strategies: readonly StrategyScore[] }) {
  if (strategies.length === 0) {
    return <p className="text-sm text-zinc-400">No strategies yet: start the engine with `pnpm engine`.</p>;
  }
  return (
    <div className="flex flex-col gap-3">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Strategy</TableHead>
            <TableHead>Rating</TableHead>
            <TableHead className="text-right">Backtest score</TableHead>
            <TableHead className="text-right">Live score</TableHead>
            <TableHead className="text-right">Live P&amp;L</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {strategies.map((s) => (
            <TableRow key={s.strategy}>
              <TableCell className="font-medium">{s.strategy}</TableCell>
              <TableCell className={RATING[s.rating].tone}>{RATING[s.rating].label}</TableCell>
              <TableCell className="text-right tabular-nums">
                {points(s.backtest)}
                <span className="block text-xs text-zinc-500">
                  {s.backtest_ran_at ? s.backtest_ran_at.slice(0, 10) : `run \`pnpm walkforward --strategy ${s.strategy}\``}
                </span>
              </TableCell>
              <TableCell className="text-right tabular-nums">{points(s.live)}</TableCell>
              <TableCell className={`text-right tabular-nums ${toneOf(s.realized_pnl)}`}>
                {formatMoney(s.realized_pnl, { signed: true })}
                <span className="block text-xs text-zinc-500">
                  {plural(s.bots, "bot")}, {plural(s.trades, "trade")}
                </span>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      <p className="text-xs text-zinc-500">
        Rated by the lower of the two scores. Live results include deleted bots, so closing a bad bot doesn&apos;t hide its
        losses. A good backtest is not a promise.
      </p>
    </div>
  );
}

/** The score of one bot, if the API has it. */
export const scoreOf = (scores: Scores, id: string): BotScore | undefined => scores.bots.find((b) => b.bot_id === id);
