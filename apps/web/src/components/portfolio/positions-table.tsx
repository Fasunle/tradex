import Link from "next/link";

import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { botLabel, formatDuration, formatMoney, formatPct, formatQty, signOf } from "@/lib/format";
import type { Portfolio } from "@/lib/server-api";

type Position = Portfolio["positions"][number];

interface PositionsTableProps {
  positions: readonly Position[];
  /** Bot pages: stop distance, time in trade and the research link (spec 012). */
  context?: { now: Date } | undefined;
  showBot?: boolean;
}

export function PositionsTable({ positions, context, showBot = true }: PositionsTableProps) {
  if (positions.length === 0) {
    return <p className="text-sm text-zinc-400">No open positions.</p>;
  }
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Symbol</TableHead>
          {showBot ? <TableHead>Bot</TableHead> : null}
          <TableHead className="text-right">Quantity</TableHead>
          <TableHead className="text-right">Avg price</TableHead>
          <TableHead className="text-right">Last</TableHead>
          <TableHead className="text-right">Unrealized P&L</TableHead>
          <TableHead className="text-right">Stop</TableHead>
          {context ? (
            <>
              <TableHead className="text-right">To stop</TableHead>
              <TableHead className="text-right">In trade</TableHead>
              <TableHead>Research</TableHead>
            </>
          ) : null}
        </TableRow>
      </TableHeader>
      <TableBody>
        {positions.map((p) => {
          const pnl = p.unrealized_pnl ?? null;
          const tone = pnl === null ? "" : signOf(pnl) < 0 ? "text-red-400" : "text-emerald-400";
          return (
            <TableRow key={`${p.bot_id}:${p.venue}:${p.symbol}`}>
              <TableCell className="font-medium">{p.symbol}</TableCell>
              {showBot ? <TableCell className="text-zinc-400">{botLabel(p.bot_id)}</TableCell> : null}
              <TableCell className="text-right tabular-nums">{formatQty(p.quantity)}</TableCell>
              <TableCell className="text-right tabular-nums">{formatMoney(p.average_price)}</TableCell>
              <TableCell className="text-right tabular-nums">{formatMoney(p.last_price)}</TableCell>
              <TableCell className={`text-right tabular-nums ${tone}`}>{formatMoney(pnl, { signed: true })}</TableCell>
              <TableCell className="text-right tabular-nums">{formatMoney(p.stop)}</TableCell>
              {context ? (
                <>
                  <TableCell className="text-right tabular-nums">{formatPct(p.stop_distance ?? null)}</TableCell>
                  <TableCell className="text-right tabular-nums">
                    {p.opened_at ? formatDuration(context.now.getTime() - Date.parse(p.opened_at)) : "—"}
                  </TableCell>
                  <TableCell>
                    {p.report_id ? (
                      <Link href={`/research/${encodeURIComponent(p.report_id)}`} className="underline underline-offset-4">
                        Thesis
                      </Link>
                    ) : (
                      <span className="text-zinc-500">—</span>
                    )}
                  </TableCell>
                </>
              ) : null}
            </TableRow>
          );
        })}
      </TableBody>
    </Table>
  );
}
