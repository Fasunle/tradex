import Link from "next/link";

import { toneOf } from "@/components/bots/bot-card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatDuration, formatMoney, formatPct } from "@/lib/format";
import type { Journal, JournalFilters, JournalTrade, MissedTrade } from "@/lib/server-api";

/** Market conditions in plain words; `pct` ones are fractions. */
const FACTS: Record<string, { label: string; pct: boolean }> = {
  return_1: { label: "Change over 1 bar", pct: true },
  return_5: { label: "Change over 5 bars", pct: true },
  return_20: { label: "Change over 20 bars", pct: true },
  return_60: { label: "Change over 60 bars", pct: true },
  above_sma_20: { label: "Above its 20-bar average", pct: true },
  above_sma_50: { label: "Above its 50-bar average", pct: true },
  above_sma_200: { label: "Above its 200-bar average", pct: true },
  from_high_20: { label: "Below its 20-bar high", pct: true },
  rsi_2: { label: "RSI (2)", pct: false },
  rsi_14: { label: "RSI (14)", pct: false },
  atr_14: { label: "Typical move per bar", pct: true },
  volatility_20: { label: "Yearly volatility", pct: true },
  volume_ratio_20: { label: "Volume against its average", pct: false },
};

export function factText(name: string, value: number): string {
  return FACTS[name]?.pct ? formatPct(String(value), 1, { signed: true }) : value.toFixed(2);
}
const factLabel = (name: string) => FACTS[name]?.label ?? name;

const day = (at: string) => at.slice(0, 16).replace("T", " ");
const RESULT = { won: "Won", lost: "Lost", even: "Even" } as const;
const FILTERS = [
  [undefined, "All"],
  ["won", "Won"],
  ["lost", "Lost"],
] as const;

function filterHref(result: JournalFilters["result"], bot: string | undefined): string {
  const query = new URLSearchParams({ ...(result ? { result } : {}), ...(bot ? { bot } : {}) }).toString();
  return query ? `/journal?${query}` : "/journal";
}

export function JournalSummary({ journal: j, filters }: { journal: Journal; filters: JournalFilters }) {
  return (
    <div className="flex flex-col gap-4 text-sm">
      <p>
        <span className="text-emerald-400">{j.won} won</span> · <span className="text-red-400">{j.lost} lost</span> · {j.even} even ·{" "}
        <span className={toneOf(j.pnl)}>{formatMoney(j.pnl, { signed: true })}</span> after fees · {j.missed_total} buys never happened
        {filters.bot ? <span className="text-zinc-400"> ({filters.bot} only)</span> : null}
      </p>
      <nav aria-label="Filter trades" className="flex flex-wrap gap-4">
        {FILTERS.map(([value, label]) => (
          <Link
            key={label}
            href={filterHref(value, filters.bot)}
            aria-current={filters.result === value ? "page" : undefined}
            className={filters.result === value ? "font-medium" : "text-zinc-400 hover:underline"}
          >
            {label}
          </Link>
        ))}
        <a href="/api/journal/export.csv" download className="underline underline-offset-4">
          Download everything (CSV)
        </a>
      </nav>
    </div>
  );
}

function Market({ facts, params, regime }: { facts: JournalTrade["facts"]; params: JournalTrade["params"]; regime: string | null }) {
  const known = Object.entries(facts).filter((f): f is [string, number] => f[1] !== null);
  if (known.length === 0) return null;
  return (
    <details className="mt-1">
      <summary className="cursor-pointer text-xs text-zinc-500">Market and settings at that moment</summary>
      <dl className="mt-2 grid gap-x-6 gap-y-1 text-xs sm:grid-cols-2">
        {known.map(([name, value]) => (
          <div key={name} className="flex justify-between gap-2">
            <dt className="text-zinc-500">{factLabel(name)}</dt>
            <dd className="tabular-nums">{factText(name, value)}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-2 text-xs text-zinc-500">
        Market: {regime === "risk_off" ? "cautious" : "normal"} · Settings: {JSON.stringify(params)}
      </p>
    </details>
  );
}

export function TradeList({ trades }: { trades: readonly JournalTrade[] }) {
  if (trades.length === 0) return <p className="text-sm text-zinc-400">No closed trades here yet.</p>;
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Trade</TableHead>
          <TableHead className="text-right">Result</TableHead>
          <TableHead>Why</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {trades.map((t) => (
          <TableRow key={`${t.bot_id}-${t.symbol}-${t.closed_at}`}>
            <TableCell className="align-top">
              <p className="font-medium">{t.symbol}</p>
              <p className="text-xs text-zinc-500">
                {t.bot_id}
                {t.strategy ? ` · ${t.strategy}` : ""}
              </p>
              <p className="text-xs tabular-nums text-zinc-500">
                Closed {day(t.closed_at)}
                {t.hold_hours ? ` after ${formatDuration(Number(t.hold_hours) * 3_600_000)}` : ""}
              </p>
            </TableCell>
            <TableCell className="text-right align-top tabular-nums">
              <p className={toneOf(t.pnl)}>
                {RESULT[t.result]} {formatMoney(t.pnl, { signed: true })}
              </p>
              <p className="text-xs text-zinc-500">
                {formatPct(t.pnl_pct, 1, { signed: true })}
                {t.r_multiple ? ` · ${t.r_multiple}× the planned loss` : ""}
              </p>
              <p className="text-xs text-zinc-500">
                {formatMoney(t.average_cost)} → {formatMoney(t.exit_price)}
              </p>
            </TableCell>
            <TableCell className="max-w-md whitespace-normal align-top">
              <p>Bought: {t.entry_reason ?? "not recorded (before the journal)"}</p>
              <p>Sold: {t.exit_reason}</p>
              <Market facts={t.facts} params={t.params} regime={t.regime} />
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

export function MissedList({ missed }: { missed: readonly MissedTrade[] }) {
  if (missed.length === 0) return <p className="text-sm text-zinc-400">None so far.</p>;
  return (
    <ul className="flex flex-col gap-2 text-sm">
      {missed.map((m) => (
        <li key={`${m.bot_id}-${m.symbol}-${m.at}`} className="rounded-md border border-zinc-800 p-3">
          <p>
            <span className="font-medium">{m.symbol}</span> at {formatMoney(m.price)}{" "}
            <span className="text-xs text-zinc-500">
              {m.bot_id} · {day(m.at)}
            </span>
          </p>
          <p className="text-zinc-400">
            Wanted because: {m.reason}. What happened: {m.outcome.replace("_", " ")} ({m.detail})
          </p>
          <Market facts={m.facts} params={m.params} regime={m.regime} />
        </li>
      ))}
    </ul>
  );
}

export function Comparison({ journal: j }: { journal: Journal }) {
  if (j.comparison.length === 0) {
    return (
      <p className="text-sm text-zinc-400">
        Needs {j.comparison_needs} wins and {j.comparison_needs} losses with recorded market conditions.
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-3">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>At the moment of buying (average)</TableHead>
            <TableHead className="text-right">Winners</TableHead>
            <TableHead className="text-right">Losers</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {j.comparison.map((c) => (
            <TableRow key={c.fact}>
              <TableCell>{factLabel(c.fact)}</TableCell>
              <TableCell className="text-right tabular-nums">{factText(c.fact, c.won)}</TableCell>
              <TableCell className="text-right tabular-nums">{factText(c.fact, c.lost)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      <p className="text-xs text-zinc-500">A hint for your review, not a rule: with few trades these differences are often luck.</p>
    </div>
  );
}
