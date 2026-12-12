"use client";

import type { TradexClient } from "@tradex/api-client";
import { useMemo, useState } from "react";

import { browserApi } from "@/lib/commands";
import { formatQty } from "@/lib/format";
import { type CandleRow, depth, type FillRow, type Level } from "@/lib/market";
import { usePoll } from "@/lib/use-poll";

import { CandleChart, type StopLine } from "./candle-chart";

type Tf = "15m" | "1h" | "1d";
const TIMEFRAMES: { value: Tf; label: string }[] = [
  { value: "15m", label: "15m" },
  { value: "1h", label: "1h" },
  { value: "1d", label: "1d" },
];
/** Book and trades every 2 s (spec 012); candles change slowly, so less often. */
export const POLL_MS = { book: 2000, trades: 2000, candles: 15000 } as const;

interface Trade {
  at: string;
  price: string;
  size: string;
  side?: string | null;
}
interface BookData {
  at?: string | null;
  bids: Level[];
  asks: Level[];
}

function Unavailable({ what, stale }: { what: string; stale: boolean }) {
  return (
    <p role="status" className="text-sm text-amber-300">
      {stale ? `${what}: showing the last data, market data unavailable right now.` : `${what}: market data unavailable.`}
    </p>
  );
}

/** Top levels each side with cumulative-depth bars behind the sizes. */
export function OrderBook({ book }: { book: BookData }) {
  const bids = depth(book.bids);
  const asks = depth(book.asks);
  const max = Math.max(bids.at(-1)?.total ?? 0, asks.at(-1)?.total ?? 0) || 1;
  if (bids.length === 0 && asks.length === 0) return <p className="text-sm text-zinc-400">The book is empty.</p>;
  const side = (rows: typeof bids, tone: string, bar: string, label: string) => (
    <table className="w-full text-xs tabular-nums" aria-label={label}>
      <thead>
        <tr className="text-zinc-500">
          <th className="text-left font-normal">Price</th>
          <th className="text-right font-normal">Size</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((l) => (
          <tr key={l.price} className="relative">
            <td className={tone}>{l.price}</td>
            <td className="relative text-right">
              <span aria-hidden className={`absolute inset-y-0 right-0 ${bar}`} style={{ width: `${(l.total / max) * 100}%` }} />
              <span className="relative">{formatQty(l.size)}</span>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
  return (
    <div className="grid grid-cols-2 gap-4">
      {side(bids, "text-emerald-400", "bg-emerald-500/15", "Bids")}
      {side(asks, "text-red-400", "bg-red-500/15", "Asks")}
    </div>
  );
}

export function TradesList({ trades }: { trades: readonly Trade[] }) {
  if (trades.length === 0) return <p className="text-sm text-zinc-400">No recent trades.</p>;
  return (
    <table className="w-full text-xs tabular-nums" aria-label="Recent trades">
      <thead>
        <tr className="text-zinc-500">
          <th className="text-left font-normal">Time</th>
          <th className="text-right font-normal">Price</th>
          <th className="text-right font-normal">Size</th>
        </tr>
      </thead>
      <tbody>
        {trades.map((t, i) => (
          <tr key={`${t.at}-${i}`}>
            <td className="text-zinc-400">{t.at.slice(11, 19)}</td>
            <td className={`text-right ${t.side === "sell" ? "text-red-400" : t.side === "buy" ? "text-emerald-400" : ""}`}>{t.price}</td>
            <td className="text-right">{formatQty(t.size)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

interface ScreenProps {
  pair: string;
  symbol: string;
  fills: readonly FillRow[];
  stops: readonly StopLine[];
  api?: TradexClient;
}

/** Live panels for one symbol, polled while the tab is visible. Shown, never traded on. */
export function MarketScreen({ pair, symbol, fills, stops, api }: ScreenProps) {
  const [tf, setTf] = useState<Tf>("15m");
  const client = useMemo(() => api ?? browserApi(), [api]);
  const path = { pair };
  const candles = usePoll<CandleRow[]>(
    async () => (await client.GET("/market/crypto/{pair}/candles", { params: { path, query: { tf } } })).data ?? null,
    tf === "1d" ? 60_000 : POLL_MS.candles,
    `${pair}:${tf}`,
  );
  const book = usePoll<BookData>(
    async () => (await client.GET("/market/crypto/{pair}/book", { params: { path } })).data ?? null,
    POLL_MS.book,
    pair,
  );
  const trades = usePoll<Trade[]>(
    async () => (await client.GET("/market/crypto/{pair}/trades", { params: { path } })).data ?? null,
    POLL_MS.trades,
    pair,
  );

  return (
    <div className="flex flex-col gap-6">
      <div className="flex gap-2" role="group" aria-label="Timeframe">
        {TIMEFRAMES.map((t) => (
          <button
            key={t.value}
            type="button"
            aria-pressed={tf === t.value}
            onClick={() => setTf(t.value)}
            className={`rounded-md border px-3 py-1 text-sm ${tf === t.value ? "border-zinc-400 bg-zinc-800" : "border-zinc-700"}`}
          >
            {t.label}
          </button>
        ))}
      </div>
      {candles.failed ? <Unavailable what="Candles" stale={candles.data !== null} /> : null}
      {candles.data ? <CandleChart rows={candles.data} symbol={symbol} fills={fills} stops={stops} /> : null}
      {candles.data?.length === 0 ? (
        <p className="text-sm text-zinc-400">{tf === "1d" ? "No stored daily bars: run `pnpm backfill`." : "No candles."}</p>
      ) : null}
      <div className="grid gap-6 lg:grid-cols-2">
        <section className="flex flex-col gap-2">
          <h2 className="text-sm font-medium text-zinc-300">Order book</h2>
          {book.failed ? <Unavailable what="Order book" stale={book.data !== null} /> : null}
          {book.data ? <OrderBook book={book.data} /> : null}
        </section>
        <section className="flex flex-col gap-2">
          <h2 className="text-sm font-medium text-zinc-300">Recent trades</h2>
          {trades.failed ? <Unavailable what="Trades" stale={trades.data !== null} /> : null}
          {trades.data ? <TradesList trades={trades.data} /> : null}
        </section>
      </div>
      <p className="text-xs text-zinc-500">Public Alpaca data, refreshed every 2 s while this tab is visible. Shown only: the engine trades on its own feeds.</p>
    </div>
  );
}
