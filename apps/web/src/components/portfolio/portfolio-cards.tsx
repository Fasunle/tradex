import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import { formatMoney, formatShare, signOf } from "@/lib/format";
import type { Portfolio } from "@/lib/server-api";

function pnlClass(value: string): string {
  const s = signOf(value);
  if (s > 0) return "text-emerald-400";
  return s < 0 ? "text-red-400" : "text-zinc-100";
}

function Stat({ label, value, className = "" }: { label: string; value: string; className?: string }) {
  return (
    <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4">
      <p className="text-xs uppercase tracking-wide text-zinc-500">{label}</p>
      <p className={`mt-1 text-xl font-semibold tabular-nums ${className}`}>{value}</p>
    </div>
  );
}

/** Headline numbers from the engine's latest state (Decimal strings, shown as sent). */
export function PortfolioCards({ portfolio: p }: { portfolio: Portfolio }) {
  const b = p.breakers;
  const halted = b.killed || b.halted || b.reconciliation_halted;
  return (
    <section aria-label="Portfolio" className="flex flex-col gap-4">
      {p.stale ? (
        <p role="status" className="rounded-md border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-sm text-amber-300">
          No update from the engine for over 3 minutes: these numbers may be out of date. Is `pnpm engine` running?
        </p>
      ) : null}
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Badge variant={halted ? "destructive" : "secondary"}>
          {b.killed ? "Kill switch: halted" : halted ? "Entries halted" : b.entries_enabled ? "Trading" : "Entries paused"}
        </Badge>
        {p.pending_approvals > 0 ? (
          <Link href="/proposals" className="text-amber-300 underline-offset-4 hover:underline">
            {p.pending_approvals} proposal{p.pending_approvals === 1 ? "" : "s"} waiting for you
          </Link>
        ) : null}
      </div>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-6">
        <Stat label="Equity" value={formatMoney(p.equity)} />
        <Stat label="Cash" value={formatMoney(p.cash)} />
        <Stat label="Trading capital" value={formatMoney(p.trading_capital)} />
        <Stat label="Exposure" value={formatShare(p.exposure, p.trading_capital)} />
        <Stat label="P&L today" value={formatMoney(p.pnl_today, { signed: true })} className={pnlClass(p.pnl_today)} />
        <Stat label="P&L total" value={formatMoney(p.pnl_total, { signed: true })} className={pnlClass(p.pnl_total)} />
      </div>
    </section>
  );
}
