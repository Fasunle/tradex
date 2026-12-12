import Link from "next/link";

import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatPct } from "@/lib/format";
import type { Backtest, BacktestSummary } from "@/lib/server-api";

import { BacktestChart } from "./backtest-chart";

type Metrics = Record<string, string | null | undefined>;

const DASH = "—";
const num = (v: string | null | undefined, dp = 2) => (v == null ? DASH : Number(v).toFixed(dp));
const pct = (v: string | null | undefined) => formatPct(v ?? null, 1, { signed: true });
const day = (iso: string) => iso.slice(0, 10);

/** The metrics shown for a run and for each fold: [label, format]. */
const METRICS: [string, string, (v: string | null | undefined) => string][] = [
  ["total_return", "Total return", pct],
  ["cagr", "CAGR", pct],
  ["sharpe", "Sharpe", (v) => num(v)],
  ["sortino", "Sortino", (v) => num(v)],
  ["max_drawdown", "Max drawdown", pct],
  ["trades", "Trades", (v) => num(v, 0)],
  ["win_rate", "Win rate", (v) => formatPct(v ?? null, 0)],
  ["profit_factor", "Profit factor", (v) => num(v)],
  ["exposure", "Time invested", (v) => formatPct(v ?? null, 0)],
  ["turnover", "Turnover / yr", (v) => (v == null ? DASH : `${num(v, 1)}x`)],
];

const HOW_TO = "Run `pnpm walkforward --strategy <name>` to test a strategy on unseen windows.";

export function BacktestsTable({ runs }: { runs: readonly BacktestSummary[] }) {
  if (runs.length === 0) return <p className="text-sm text-zinc-400">No walk-forward results yet. {HOW_TO}</p>;
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Strategy</TableHead>
          <TableHead>Out-of-sample</TableHead>
          <TableHead className="text-right">Total return</TableHead>
          <TableHead className="text-right">Sharpe</TableHead>
          <TableHead className="text-right">Max drawdown</TableHead>
          <TableHead className="text-right">Folds</TableHead>
          <TableHead>Ran</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {runs.map((r) => {
          const m = r.metrics as Metrics;
          return (
            <TableRow key={r.strategy}>
              <TableCell>
                <Link href={`/backtests/${encodeURIComponent(r.strategy)}`} className="font-medium hover:underline">
                  {r.strategy}
                </Link>
                <p className="text-xs text-zinc-500">{r.sizing}</p>
              </TableCell>
              <TableCell className="tabular-nums text-zinc-400">
                {day(r.start)} → {day(r.end)}
              </TableCell>
              <TableCell className="text-right tabular-nums">{pct(m.total_return)}</TableCell>
              <TableCell className="text-right tabular-nums">{num(m.sharpe)}</TableCell>
              <TableCell className="text-right tabular-nums">{pct(m.max_drawdown)}</TableCell>
              <TableCell className="text-right tabular-nums">{r.folds}</TableCell>
              <TableCell className="tabular-nums text-zinc-400">{day(r.ran_at)}</TableCell>
            </TableRow>
          );
        })}
      </TableBody>
    </Table>
  );
}

function MetricsGrid({ metrics }: { metrics: Metrics }) {
  return (
    <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-5">
      {METRICS.map(([key, label, show]) => (
        <div key={key} className="flex flex-col">
          <dt className="text-xs text-zinc-500">{label}</dt>
          <dd className="tabular-nums">{show(metrics[key])}</dd>
        </div>
      ))}
    </dl>
  );
}

const paramText = (params: Record<string, unknown>) =>
  Object.entries(params)
    .map(([k, v]) => `${k}=${String(v)}`)
    .join(", ");

/** One strategy's latest walk-forward: curve, metrics, folds and how stable the chosen params were. */
export function BacktestView({ run }: { run: Backtest }) {
  const m = run.metrics as Metrics;
  return (
    <div className="flex flex-col gap-8">
      <p className="text-sm text-zinc-400">
        {day(run.start)} → {day(run.end)} · {run.sizing} · objective {run.objective} · ran {day(run.ran_at)}
        {run.risk_level ? ` · ${run.risk_level}` : ""}
      </p>
      <BacktestChart points={run.equity} label={run.strategy} />
      <section className="flex flex-col gap-3">
        <h2 className="text-sm font-medium text-zinc-300">Out-of-sample metrics</h2>
        <MetricsGrid metrics={m} />
        <p className="text-xs text-zinc-500">
          In-sample {run.objective} (chosen params, mean) {num(run.in_sample_score)} · out-of-sample{" "}
          {num(run.out_of_sample_score)}. A big drop means the tuning mostly fitted noise.
        </p>
      </section>
      <section className="flex flex-col gap-3">
        <h2 className="text-sm font-medium text-zinc-300">Folds</h2>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>#</TableHead>
              <TableHead>Train</TableHead>
              <TableHead>Test</TableHead>
              <TableHead>Params</TableHead>
              <TableHead className="text-right">Train score</TableHead>
              <TableHead className="text-right">Test return</TableHead>
              <TableHead className="text-right">Test Sharpe</TableHead>
              <TableHead className="text-right">Test max DD</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {run.fold_results.map((f) => {
              const t = f.test as Metrics;
              return (
                <TableRow key={f.index}>
                  <TableCell>{f.index}</TableCell>
                  <TableCell className="tabular-nums text-zinc-400">
                    {day(f.train_start)} → {day(f.train_end)}
                  </TableCell>
                  <TableCell className="tabular-nums text-zinc-400">
                    {day(f.test_start)} → {day(f.test_end)}
                  </TableCell>
                  <TableCell className="font-mono text-xs">{paramText(f.params)}</TableCell>
                  <TableCell className="text-right tabular-nums">{num(f.train_score)}</TableCell>
                  <TableCell className="text-right tabular-nums">{pct(t.total_return)}</TableCell>
                  <TableCell className="text-right tabular-nums">{num(t.sharpe)}</TableCell>
                  <TableCell className="text-right tabular-nums">{pct(t.max_drawdown)}</TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      </section>
      <section className="flex flex-col gap-3">
        <h2 className="text-sm font-medium text-zinc-300">Parameter stability (times chosen)</h2>
        <ul className="flex flex-col gap-1 text-sm">
          {Object.entries(run.param_stability).map(([name, counts]) => (
            <li key={name}>
              <span className="font-mono">{name}</span>:{" "}
              {counts.map((c) => `${String(c.value)} ×${c.count}`).join(", ")}
            </li>
          ))}
        </ul>
        <p className="text-xs text-zinc-500">The same values chosen fold after fold suggest a robust strategy.</p>
      </section>
    </div>
  );
}

export { HOW_TO };
