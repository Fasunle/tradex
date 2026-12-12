import Link from "next/link";

import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatMoney, formatPct } from "@/lib/format";
import type { ReportSummary, Scorecard } from "@/lib/server-api";

const VERDICT_TONE: Record<string, string> = {
  buy: "text-emerald-400",
  bullish: "text-emerald-400",
  avoid: "text-red-400",
  bearish: "text-red-400",
};

export function ReportsTable({ reports }: { reports: readonly ReportSummary[] }) {
  if (reports.length === 0) {
    return <p className="text-sm text-zinc-400">No research yet. Run `pnpm research SYMBOL` or let the nightly run work.</p>;
  }
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Date</TableHead>
          <TableHead>Symbol</TableHead>
          <TableHead>Verdict</TableHead>
          <TableHead className="text-right">Conviction</TableHead>
          <TableHead className="text-right">Horizon</TableHead>
          <TableHead className="text-right">Entry</TableHead>
          <TableHead className="text-right">Cost</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {reports.map((r) => (
          <TableRow key={r.id}>
            <TableCell className="tabular-nums text-zinc-400">{r.as_of.slice(0, 10)}</TableCell>
            <TableCell>
              <Link href={`/research/${encodeURIComponent(r.id)}`} className="font-medium underline-offset-4 hover:underline">
                {r.symbol}
              </Link>
            </TableCell>
            <TableCell className={VERDICT_TONE[r.verdict] ?? ""}>
              {r.verdict}
              {r.unverified_sources > 0 ? <span className="ml-2 text-xs text-amber-300">{r.unverified_sources} unverified source(s)</span> : null}
            </TableCell>
            <TableCell className="text-right tabular-nums">{r.conviction}/5</TableCell>
            <TableCell className="text-right tabular-nums">{r.horizon_days}d</TableCell>
            <TableCell className="text-right tabular-nums">{formatMoney(r.entry_price)}</TableCell>
            <TableCell className="text-right tabular-nums">{formatMoney(r.cost_usd)}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

type Row = { verdict?: unknown; conviction?: unknown; reports?: unknown; hit_rate?: unknown; avg_excess?: unknown };

/** A value from a `{horizon: number | null}` map in the snapshot JSON; anything else is missing. */
function at(map: unknown, horizon: number): number | null {
  if (map === null || typeof map !== "object") return null;
  const v = (map as Record<string, unknown>)[String(horizon)];
  return typeof v === "number" ? v : null;
}

/** Did the research calls work? Hit rate and excess return vs the benchmark per horizon. */
export function ScorecardTable({ scorecard }: { scorecard: Scorecard }) {
  if (scorecard.rows.length === 0) {
    return (
      <p className="text-sm text-zinc-400">
        No scored reports yet. Reports are scored after 5 trading days, by the nightly run or `pnpm scorecard`.
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-2">
      <p className="text-xs text-zinc-500">
        {scorecard.reports} reports{scorecard.benchmark ? ` vs ${scorecard.benchmark}` : ""}
        {scorecard.as_of ? `, as of ${scorecard.as_of.slice(0, 10)}` : ""}. Hit rate / average excess return.
      </p>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Verdict</TableHead>
            <TableHead className="text-right">Conviction</TableHead>
            <TableHead className="text-right">Reports</TableHead>
            {scorecard.horizons.map((h) => (
              <TableHead key={h} className="text-right">
                {h}d
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {(scorecard.rows as Row[]).map((row, i) => (
            <TableRow key={`${String(row.verdict)}:${String(row.conviction)}:${i}`}>
              <TableCell>{String(row.verdict ?? "—")}</TableCell>
              <TableCell className="text-right tabular-nums">{String(row.conviction ?? "—")}</TableCell>
              <TableCell className="text-right tabular-nums">{String(row.reports ?? "—")}</TableCell>
              {scorecard.horizons.map((h) => (
                <TableCell key={h} className="text-right tabular-nums">
                  {formatPct(at(row.hit_rate, h), 0)} / {formatPct(at(row.avg_excess, h), 1, { signed: true })}
                </TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
