import Link from "next/link";

import { MARKETS, toneOf } from "@/components/bots/bot-card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatMoney, formatPct, formatShare } from "@/lib/format";
import type { BotHealth, Health } from "@/lib/server-api";

type Status = BotHealth["status"];

/** 🟢 as backtested · 🟡 drifting · 🔴 broken · ⚪ not enough data (spec 012 D2). */
export const STATUS: Record<Status, { dot: string; label: string; tone: string }> = {
  green: { dot: "🟢", label: "As backtested", tone: "text-emerald-400" },
  yellow: { dot: "🟡", label: "Drifting", tone: "text-amber-300" },
  red: { dot: "🔴", label: "Broken", tone: "text-red-400" },
  unknown: { dot: "⚪", label: "Not enough data", tone: "text-zinc-400" },
};

export function HealthDot({ status }: { status: Status }) {
  const s = STATUS[status];
  return (
    <span role="img" aria-label={s.label} title={s.label}>
      {s.dot}
    </span>
  );
}

function Limit({ label, value, limit, note }: { label: string; value: string; limit: string; note: string }) {
  return (
    <div className="flex flex-col rounded-lg border border-zinc-800 p-3">
      <dt className="text-xs text-zinc-500">{label}</dt>
      <dd className="tabular-nums">{value}</dd>
      <dd className="text-xs text-zinc-500">
        {limit} · {note}
      </dd>
    </div>
  );
}

/** Your portfolio against the risk engine's limits (drawdown and the daily-loss breaker). */
export function LimitsCards({ health: h }: { health: Health }) {
  const lossUsed =
    h.daily_pnl !== null && h.daily_loss_limit !== null && h.daily_pnl.startsWith("-")
      ? formatShare(h.daily_pnl.slice(1), h.daily_loss_limit, 0)
      : null;
  return (
    <dl className="grid gap-3 text-sm sm:grid-cols-2">
      <Limit
        label="Drawdown from peak"
        value={formatPct(h.current_drawdown, 1)}
        limit={`sizes halve at ${formatPct(h.cut_drawdown, 0)}, kill switch at ${formatPct(h.kill_drawdown, 0)}`}
        note={h.as_of ? `as of ${h.as_of.slice(0, 16).replace("T", " ")} UTC` : "engine hasn't published"}
      />
      <Limit
        label="Today's P&L"
        value={formatMoney(h.daily_pnl, { signed: true })}
        limit={`daily-loss breaker at -${formatMoney(h.daily_loss_limit)}`}
        note={lossUsed ? `${lossUsed} of it used` : "no loss today"}
      />
    </dl>
  );
}

/** A status per bot with the suggested action and the numbers behind it. You decide. */
export function HealthTable({ health: h }: { health: Health }) {
  if (h.bots.length === 0) {
    return (
      <p className="text-sm text-zinc-400">
        No bots yet.{" "}
        <Link href="/bots/new" className="underline underline-offset-4">
          Create one
        </Link>{" "}
        to see its health here.
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-3">
      <ul className="flex flex-wrap gap-3 text-sm" aria-label="Health per market">
        {h.markets.map((m) => (
          <li key={m.asset_class} className="rounded-md border border-zinc-800 px-3 py-1">
            <HealthDot status={m.status} /> {MARKETS[m.asset_class] ?? m.asset_class}{" "}
            <span className="text-zinc-500">({m.bots})</span>
          </li>
        ))}
      </ul>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Bot</TableHead>
            <TableHead>Health</TableHead>
            <TableHead className="text-right">Live return</TableHead>
            <TableHead className="text-right">Backtest 10th / median</TableHead>
            <TableHead>Suggestion</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {h.bots.map((b) => (
            <TableRow key={b.bot_id}>
              <TableCell>
                <Link href={`/bots/${encodeURIComponent(b.bot_id)}`} className="font-medium hover:underline">
                  {b.bot_id}
                </Link>
                <p className="text-xs text-zinc-500">{b.strategy}</p>
              </TableCell>
              <TableCell className={STATUS[b.status].tone}>
                <HealthDot status={b.status} /> {STATUS[b.status].label}
              </TableCell>
              <TableCell className={`text-right tabular-nums ${toneOf(b.live_return)}`}>
                {formatPct(b.live_return, 1, { signed: true })}
                <span className="block text-xs text-zinc-500">{b.days} days</span>
              </TableCell>
              <TableCell className="text-right tabular-nums">
                {formatPct(b.p10, 1, { signed: true })} / {formatPct(b.p50, 1, { signed: true })}
              </TableCell>
              <TableCell className="max-w-sm">
                <p>{b.action}</p>
                <p className="text-xs text-zinc-500">{b.reason}</p>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      <p className="text-xs text-zinc-500">
        Each bot&apos;s live return is compared with returns resampled from its strategy&apos;s latest walk-forward.
        Statuses only suggest: nothing pauses a bot automatically.
      </p>
    </div>
  );
}
