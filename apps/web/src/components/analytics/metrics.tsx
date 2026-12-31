import { MARKETS, toneOf } from "@/components/bots/bot-card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatMoney, formatPct, signOf } from "@/lib/format";
import type { AnalyticsFilters, AnalyticsReport } from "@/lib/server-api";

import { RollingSharpeChart } from "./rolling-sharpe-chart";

const DASH = "—";
const RANGES: { value: AnalyticsFilters["range"]; label: string }[] = [
  { value: "1m", label: "1 month" },
  { value: "3m", label: "3 months" },
  { value: "1y", label: "1 year" },
  { value: "all", label: "All" },
];
const num = (v: string | null | undefined, dp = 2) => (v == null ? DASH : Number(v).toFixed(dp));
const pct = (v: string | null | undefined, dp = 1) => formatPct(v ?? null, dp, { signed: true });

/** Filters as a plain GET form: works without JavaScript and keeps the URL shareable. */
export function AnalyticsFilterForm({ filters, bots }: { filters: AnalyticsFilters; bots: readonly string[] }) {
  return (
    <form method="get" action="/analytics" className="flex flex-wrap items-end gap-3 text-sm" aria-label="Analytics filters">
      <label className="flex flex-col gap-1">
        <span className="text-xs text-zinc-500">Range</span>
        <select name="range" defaultValue={filters.range} className="rounded-md border border-zinc-700 bg-zinc-900 px-2 py-1">
          {RANGES.map((r) => (
            <option key={r.value} value={r.value}>
              {r.label}
            </option>
          ))}
        </select>
      </label>
      <label className="flex flex-col gap-1">
        <span className="text-xs text-zinc-500">Bot</span>
        <select name="bot" defaultValue={filters.bot ?? ""} className="rounded-md border border-zinc-700 bg-zinc-900 px-2 py-1">
          <option value="">All bots</option>
          {bots.map((b) => (
            <option key={b} value={b}>
              {b}
            </option>
          ))}
        </select>
      </label>
      <label className="flex flex-col gap-1">
        <span className="text-xs text-zinc-500">Market</span>
        <select name="market" defaultValue={filters.market ?? ""} className="rounded-md border border-zinc-700 bg-zinc-900 px-2 py-1">
          <option value="">All markets</option>
          {Object.entries(MARKETS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <button type="submit" className="rounded-md border border-zinc-700 px-3 py-1 hover:bg-zinc-800">
        Apply
      </button>
    </form>
  );
}

function Grid({ rows }: { rows: [string, string, string?][] }) {
  return (
    <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
      {rows.map(([label, value, tone]) => (
        <div key={label} className="flex flex-col">
          <dt className="text-xs text-zinc-500">{label}</dt>
          <dd className={`tabular-nums ${tone ?? ""}`}>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function ReturnsGrid({ report }: { report: AnalyticsReport }) {
  const r = report.returns;
  if (r.days === 0) return <p className="text-sm text-zinc-400">Needs daily marks from a running bot: they start when the engine runs.</p>;
  return (
    <Grid
      rows={[
        ["Return", pct(r.total_return), toneOf(r.total_return)],
        ["Volatility (yr)", formatPct(r.volatility, 1)],
        ["Sharpe (yr)", num(r.sharpe)],
        ["Max drawdown", formatPct(r.max_drawdown, 1)],
        ["Days", String(r.days)],
      ]}
    />
  );
}

export function TradeQualityGrid({ report }: { report: AnalyticsReport }) {
  const t = report.trades;
  if (t.trades === 0) return <p className="text-sm text-zinc-400">No closed trades in this range.</p>;
  return (
    <Grid
      rows={[
        ["Closed trades", `${t.trades} (${t.wins} won, ${t.losses} lost)`],
        ["Win rate", formatPct(t.win_rate, 0)],
        ["Profit factor", num(t.profit_factor)],
        ["Expectancy / trade", formatMoney(t.expectancy, { signed: true }), toneOf(t.expectancy)],
        ["Average win", formatMoney(t.average_win, { signed: true }), "text-emerald-400"],
        ["Average loss", formatMoney(t.average_loss, { signed: true }), "text-red-400"],
        ["Average hold", t.average_hold_hours == null ? DASH : `${num(t.average_hold_hours, 1)} h`],
        ["Realized P&L", formatMoney(t.realized_pnl, { signed: true }), toneOf(t.realized_pnl)],
      ]}
    />
  );
}

export function ExecutionGrid({ report }: { report: AnalyticsReport }) {
  const t = report.trades;
  return (
    <Grid
      rows={[
        ["Fees", formatMoney(t.fees)],
        ["Costs / P&L before costs", formatPct(t.costs_share, 1)],
        [
          "Slippage vs limit",
          t.slippage_bps == null ? DASH : `${num(t.slippage_bps)} bps`,
          t.slippage_bps == null ? "" : signOf(t.slippage_bps) > 0 ? "text-red-400" : "text-emerald-400",
        ],
        ["Fills measured", String(t.slippage_fills)],
      ]}
    />
  );
}

type Slices = AnalyticsReport["by_bot"];

function SliceTable({ title, slices, label = (k: string) => k }: { title: string; slices: Slices; label?: (k: string) => string }) {
  return (
    <Table aria-label={`P&L by ${title}`}>
      <TableHeader>
        <TableRow>
          <TableHead>{title}</TableHead>
          <TableHead className="text-right">Trades</TableHead>
          <TableHead className="text-right">P&amp;L</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {slices.map((s) => (
          <TableRow key={s.key}>
            <TableCell>{label(s.key)}</TableCell>
            <TableCell className="text-right tabular-nums">{s.trades}</TableCell>
            <TableCell className={`text-right tabular-nums ${toneOf(s.pnl)}`}>{formatMoney(s.pnl, { signed: true })}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

/** Where the realized P&L came from: by bot, strategy, symbol and market (each sums to the total). */
export function Attribution({ report }: { report: AnalyticsReport }) {
  if (report.trades.trades === 0) return <p className="text-sm text-zinc-400">Nothing to attribute yet.</p>;
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <SliceTable title="bot" slices={report.by_bot} />
      <SliceTable title="strategy" slices={report.by_strategy} />
      <SliceTable title="symbol" slices={report.by_symbol} />
      <SliceTable title="market" slices={report.by_market} label={(k) => MARKETS[k] ?? k} />
    </div>
  );
}

/** Green for gains, red for losses; stronger colour for bigger months (capped at ±10%). */
export function heatColor(ret: string): string {
  const v = Math.max(-1, Math.min(1, Number(ret) / 0.1));
  const alpha = (0.15 + 0.6 * Math.abs(v)).toFixed(2);
  return v >= 0 ? `rgba(52,211,153,${alpha})` : `rgba(248,113,113,${alpha})`;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Monthly returns as a year × month grid. */
export function MonthlyHeatmap({ months }: { months: AnalyticsReport["monthly"] }) {
  if (months.length === 0) return <p className="text-sm text-zinc-400">Needs daily marks from a running bot.</p>;
  const byYear = new Map<string, Map<number, string>>();
  for (const m of months) {
    const [year = "", month = "1"] = m.month.split("-");
    const row = byYear.get(year) ?? new Map<number, string>();
    row.set(Number(month) - 1, m.ret);
    byYear.set(year, row);
  }
  return (
    <div className="overflow-x-auto">
      <table className="text-xs tabular-nums" aria-label="Monthly returns">
        <thead>
          <tr>
            <th className="px-2 py-1 text-left text-zinc-500">Year</th>
            {MONTHS.map((m) => (
              <th key={m} className="px-2 py-1 text-zinc-500">
                {m}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {[...byYear.entries()].map(([year, row]) => (
            <tr key={year}>
              <th scope="row" className="px-2 py-1 text-left font-normal text-zinc-400">
                {year}
              </th>
              {MONTHS.map((m, i) => {
                const ret = row.get(i);
                return (
                  <td key={m} className="px-2 py-1 text-center" style={ret ? { backgroundColor: heatColor(ret) } : undefined}>
                    {ret ? pct(ret) : ""}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Open positions' value per market, as bars. */
export function ExposureBars({ exposure }: { exposure: AnalyticsReport["exposure"] }) {
  if (exposure.length === 0) return <p className="text-sm text-zinc-400">No open positions.</p>;
  return (
    <ul className="flex flex-col gap-2 text-sm" aria-label="Exposure by market">
      {exposure.map((e) => (
        <li key={e.market} className="flex items-center gap-3">
          <span className="w-24 text-zinc-400">{MARKETS[e.market] ?? e.market}</span>
          <span className="h-3 flex-1 rounded bg-zinc-800">
            <span className="block h-3 rounded bg-sky-500" style={{ width: `${Math.max(0, Math.min(100, Number(e.share ?? 0) * 100))}%` }} />
          </span>
          <span className="w-40 text-right tabular-nums">
            {formatMoney(e.value)} ({formatPct(e.share, 0)})
          </span>
        </li>
      ))}
    </ul>
  );
}

/** How the bots' daily returns move together (1 = in lockstep: less diversification). */
export function CorrelationTable({ correlation }: { correlation: AnalyticsReport["correlation"] }) {
  if (!correlation) return <p className="text-sm text-zinc-400">Needs two bots with 20 days of marks in common.</p>;
  return (
    <table className="text-xs tabular-nums" aria-label="Correlation of bots' daily returns">
      <thead>
        <tr>
          <th />
          {correlation.bots.map((b) => (
            <th key={b} className="px-2 py-1 text-zinc-500">
              {b}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {correlation.bots.map((b, i) => (
          <tr key={b}>
            <th scope="row" className="px-2 py-1 text-left font-normal text-zinc-400">
              {b}
            </th>
            {(correlation.matrix[i] ?? []).map((v, j) => (
              <td key={correlation.bots[j]} className="px-2 py-1 text-center">
                {num(v)}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function RollingSharpe({ points }: { points: AnalyticsReport["rolling_sharpe"] }) {
  if (points.length === 0) return <p className="text-sm text-zinc-400">Needs 30 days of a running bot.</p>;
  return <RollingSharpeChart points={points} />;
}
