import Link from "next/link";

import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatMoney, formatPct, formatQty, signOf } from "@/lib/format";
import type { BotAnalytics, Fill, Order, Proposal } from "@/lib/server-api";

import { toneOf } from "./bot-card";

const time = (iso: string) => iso.slice(0, 16).replace("T", " ");

export function OrdersTable({ orders }: { orders: readonly Order[] }) {
  if (orders.length === 0) return <p className="text-sm text-zinc-400">No orders yet.</p>;
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Time</TableHead>
          <TableHead>Symbol</TableHead>
          <TableHead>Side / role</TableHead>
          <TableHead className="text-right">Quantity</TableHead>
          <TableHead className="text-right">Limit</TableHead>
          <TableHead className="text-right">Stop</TableHead>
          <TableHead>Status</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {orders.map((o) => (
          <TableRow key={o.client_order_id}>
            <TableCell className="tabular-nums text-zinc-400">{time(o.created_at)}</TableCell>
            <TableCell className="font-medium">{o.symbol}</TableCell>
            <TableCell>
              {o.side} / {o.role}
            </TableCell>
            <TableCell className="text-right tabular-nums">
              {formatQty(o.filled_quantity)} of {formatQty(o.quantity)}
            </TableCell>
            <TableCell className="text-right tabular-nums">{formatMoney(o.limit_price)}</TableCell>
            <TableCell className="text-right tabular-nums">{formatMoney(o.stop_price)}</TableCell>
            <TableCell title={o.detail}>{o.status}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

/** Alpaca takes the fee of a crypto buy in the coin, not in dollars. */
function feeOf(f: Fill): string {
  return signOf(f.fee_quantity) > 0 ? `${formatQty(f.fee_quantity)} ${f.symbol.split("/")[0]}` : formatMoney(f.fee);
}

export function FillsTable({ fills }: { fills: readonly Fill[] }) {
  if (fills.length === 0) return <p className="text-sm text-zinc-400">No trades yet.</p>;
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Time</TableHead>
          <TableHead>Symbol</TableHead>
          <TableHead>Side</TableHead>
          <TableHead className="text-right">Quantity</TableHead>
          <TableHead className="text-right">Price</TableHead>
          <TableHead className="text-right">Fee</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {fills.map((f) => (
          <TableRow key={f.fill_id}>
            <TableCell className="tabular-nums text-zinc-400">{time(f.at)}</TableCell>
            <TableCell className="font-medium">{f.symbol}</TableCell>
            <TableCell className={f.side === "buy" ? "text-emerald-400" : "text-red-400"}>{f.side}</TableCell>
            <TableCell className="text-right tabular-nums">{formatQty(f.quantity)}</TableCell>
            <TableCell className="text-right tabular-nums">{formatMoney(f.price)}</TableCell>
            <TableCell className="text-right tabular-nums">{feeOf(f)}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

/** Why the bot did what it did: its proposals, the risk gate's answer and the research call. */
export function DecisionsList({ proposals }: { proposals: readonly Proposal[] }) {
  if (proposals.length === 0) return <p className="text-sm text-zinc-400">No decisions yet.</p>;
  return (
    <ul className="flex flex-col gap-2 text-sm">
      {proposals.map((p) => (
        <li key={p.id} className="flex flex-col gap-1 rounded-md border border-zinc-800 p-3">
          <div className="flex flex-wrap gap-x-3">
            <span className="tabular-nums text-zinc-500">{time(p.created_at)}</span>
            <Link href={`/proposals/${encodeURIComponent(p.id)}`} className="font-medium underline-offset-4 hover:underline">
              {p.symbol} · {formatQty(p.quantity)} @ {formatMoney(p.entry_price)}
            </Link>
            <span className="text-zinc-400">{p.status}</span>
            {p.research ? (
              <span className="text-zinc-400">
                research: {p.research.verdict} ({p.research.conviction}/5)
              </span>
            ) : null}
          </div>
          <p className="text-zinc-400">{p.reason}</p>
          <p className="text-xs text-zinc-500">{p.detail}</p>
        </li>
      ))}
    </ul>
  );
}

/** The bot's own numbers from its fills (average cost, net of fees). */
export function BotStats({ stats }: { stats: BotAnalytics | undefined }) {
  if (!stats || stats.trades === 0) return <p className="text-sm text-zinc-400">No closed trades yet.</p>;
  const rows: [string, string, string?][] = [
    ["Closed trades", String(stats.trades)],
    ["Win rate", formatPct(stats.win_rate ?? null)],
    ["Realized P&L", formatMoney(stats.realized_pnl, { signed: true }), toneOf(stats.realized_pnl)],
    ["Profit factor", stats.profit_factor ?? "—"],
    ["Fees", formatMoney(stats.fees)],
    ["Max drawdown (realized)", formatMoney(stats.max_drawdown)],
  ];
  return (
    <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-3">
      {rows.map(([label, value, tone]) => (
        <div key={label} className="flex flex-col">
          <dt className="text-xs text-zinc-500">{label}</dt>
          <dd className={`tabular-nums ${tone ?? ""}`}>{value}</dd>
        </div>
      ))}
    </dl>
  );
}
