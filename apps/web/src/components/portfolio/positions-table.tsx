import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatMoney, formatQty, signOf } from "@/lib/format";
import type { Portfolio } from "@/lib/server-api";

type Position = Portfolio["positions"][number];

export function PositionsTable({ positions }: { positions: readonly Position[] }) {
  if (positions.length === 0) {
    return <p className="text-sm text-zinc-400">No open positions.</p>;
  }
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Symbol</TableHead>
          <TableHead>Bot</TableHead>
          <TableHead className="text-right">Quantity</TableHead>
          <TableHead className="text-right">Avg price</TableHead>
          <TableHead className="text-right">Last</TableHead>
          <TableHead className="text-right">Unrealized P&L</TableHead>
          <TableHead className="text-right">Stop</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {positions.map((p) => {
          const pnl = p.unrealized_pnl ?? null;
          const tone = pnl === null ? "" : signOf(pnl) < 0 ? "text-red-400" : "text-emerald-400";
          return (
            <TableRow key={`${p.bot_id}:${p.venue}:${p.symbol}`}>
              <TableCell className="font-medium">{p.symbol}</TableCell>
              <TableCell className="text-zinc-400">{p.bot_id}</TableCell>
              <TableCell className="text-right tabular-nums">{formatQty(p.quantity)}</TableCell>
              <TableCell className="text-right tabular-nums">{formatMoney(p.average_price)}</TableCell>
              <TableCell className="text-right tabular-nums">{formatMoney(p.last_price)}</TableCell>
              <TableCell className={`text-right tabular-nums ${tone}`}>{formatMoney(pnl, { signed: true })}</TableCell>
              <TableCell className="text-right tabular-nums">{formatMoney(p.stop)}</TableCell>
            </TableRow>
          );
        })}
      </TableBody>
    </Table>
  );
}
