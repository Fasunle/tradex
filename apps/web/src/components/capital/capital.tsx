import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatMoney, formatPct, signOf } from "@/lib/format";
import type { Capital, LedgerEntry, Transfer } from "@/lib/server-api";

const tone = (v: string) => (signOf(v) < 0 ? "text-red-400" : signOf(v) > 0 ? "text-emerald-400" : "");
const day = (iso: string | null | undefined) => (iso ? iso.slice(0, 10) : "—");

function Card({ label, value, hint, className = "" }: { label: string; value: string; hint?: string; className?: string }) {
  return (
    <div className="rounded-lg border border-zinc-800 p-4">
      <p className="text-xs text-zinc-500">{label}</p>
      <p className={`mt-1 text-xl font-semibold tabular-nums ${className}`}>{value}</p>
      {hint ? <p className="mt-1 text-xs text-zinc-500">{hint}</p> : null}
    </div>
  );
}

/**
 * Where the money is (doc 09 §6): trading capital, vault, paid out, and how much of your own
 * money you have back. Returns exclude deposits, so a deposit never looks like profit.
 */
export function CapitalCards({ capital, returnExDeposits }: { capital: Capital; returnExDeposits: string | null }) {
  const total = capital.totals[0];
  if (!total) return <p className="text-sm text-zinc-400">No money recorded yet. Start the engine with `pnpm engine`: it books your broker balance to the vault the first time.</p>;
  return (
    <div className="flex flex-col gap-4">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <Card label="Trading capital" value={formatMoney(total.trading_capital)} hint="What the bots may use. Exposure never exceeds it." />
        <Card label="Vault" value={formatMoney(total.vault)} hint="Swept profits and approved deposits, locked away." />
        <Card label="Paid out" value={formatMoney(total.paid_out)} hint="Withdrawn to you." />
        <Card label="Deposited" value={formatMoney(total.net_deposits)} />
        <Card label="Realized P&L" value={formatMoney(total.realized_pnl, { signed: true })} className={tone(total.realized_pnl)} />
        <Card
          label="Return excluding deposits"
          value={formatPct(returnExDeposits, 2, { signed: true })}
          className={returnExDeposits ? tone(returnExDeposits) : ""}
          hint="Time-weighted, from the equity history."
        />
      </div>
      <p className="text-sm text-zinc-400">
        You have taken out {formatMoney(total.paid_out)} of the {formatMoney(total.net_deposits)} you put in.
      </p>
      {capital.accounts.length > 1 ? (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Venue</TableHead>
              <TableHead className="text-right">Trading</TableHead>
              <TableHead className="text-right">Vault</TableHead>
              <TableHead className="text-right">Paid out</TableHead>
              <TableHead className="text-right">Deposited</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {capital.accounts.map((a) => (
              <TableRow key={`${a.venue}:${a.currency}`}>
                <TableCell className="font-medium">{a.venue}</TableCell>
                <TableCell className="text-right tabular-nums">{formatMoney(a.trading_capital)}</TableCell>
                <TableCell className="text-right tabular-nums">{formatMoney(a.vault)}</TableCell>
                <TableCell className="text-right tabular-nums">{formatMoney(a.paid_out)}</TableCell>
                <TableCell className="text-right tabular-nums">{formatMoney(a.net_deposits)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      ) : null}
    </div>
  );
}

export function SweepHistory({ sweeps }: { sweeps: readonly LedgerEntry[] }) {
  if (sweeps.length === 0) return <p className="text-sm text-zinc-400">No sweeps yet. Profits are swept to the vault by your sweep rule.</p>;
  return (
    <ul className="flex flex-col gap-2 text-sm">
      {sweeps.map((s) => (
        <li key={s.id} className="flex flex-wrap gap-x-3">
          <span className="tabular-nums text-zinc-500">{day(s.occurred_at)}</span>
          <span className="tabular-nums text-emerald-400">{formatMoney(s.amount)}</span>
          <span className="text-zinc-400">{s.venue}</span>
          {s.reference ? <span className="text-zinc-500">{s.reference}</span> : null}
        </li>
      ))}
    </ul>
  );
}

export function TransfersTable({ transfers }: { transfers: readonly Transfer[] }) {
  if (transfers.length === 0) return <p className="text-sm text-zinc-400">No deposits or withdrawals detected yet.</p>;
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Date</TableHead>
          <TableHead>Venue</TableHead>
          <TableHead className="text-right">Amount</TableHead>
          <TableHead>Note</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {transfers.map((t) => (
          <TableRow key={t.id}>
            <TableCell className="tabular-nums text-zinc-400">{day(t.detected_at)}</TableCell>
            <TableCell>{t.venue}</TableCell>
            <TableCell className={`text-right tabular-nums ${tone(t.amount)}`}>{formatMoney(t.amount, { signed: true })}</TableCell>
            <TableCell className="text-zinc-400">{t.note}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

const EXPORTS = [
  { kind: "transfers", label: "Deposits & withdrawals" },
  { kind: "ledger", label: "Capital ledger" },
  { kind: "realized", label: "Realized P&L (closed trades)" },
] as const;

/** CSV downloads through the same-origin `/api` route (your session cookie goes with them). */
export function Exports() {
  return (
    <div className="flex flex-col gap-2 text-sm">
      <ul className="flex flex-wrap gap-4">
        {EXPORTS.map((e) => (
          <li key={e.kind}>
            <a href={`/api/capital/export.csv?kind=${e.kind}`} download className="underline underline-offset-4">
              {e.label} (CSV)
            </a>
          </li>
        ))}
      </ul>
      <p className="text-xs text-zinc-500">For your records. Not tax advice: check with a tax adviser.</p>
    </div>
  );
}
