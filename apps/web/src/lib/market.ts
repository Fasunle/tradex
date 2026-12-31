/**
 * Crypto screen helpers (spec 012 D1). Prices arrive as Decimal strings; they become numbers here
 * only for drawing (ADR 0002). Tables keep the strings.
 */
import type { UTCTimestamp } from "lightweight-charts";

export interface CandleRow {
  at: string;
  open: string;
  high: string;
  low: string;
  close: string;
  volume: string;
}

export interface Level {
  price: string;
  size: string;
}

export interface FillRow {
  side: string;
  price: string;
  quantity: string;
  at: string;
  symbol: string;
}

const PAIR = /^[A-Z0-9]{1,12}-[A-Z]{2,6}$/;

/** "BTC/USD" → "BTC-USD" (URL-safe). */
export const pairOf = (symbol: string) => symbol.replace("/", "-");

/** "BTC-USD" → "BTC/USD", or null if it isn't a pair. */
export const symbolOf = (pair: string): string | null => (PAIR.test(pair) ? pair.replace("-", "/") : null);

const ts = (iso: string) => Math.floor(Date.parse(iso) / 1000) as UTCTimestamp;

/** Candles for the chart: strictly rising times, invalid rows dropped. */
export function toCandles(rows: readonly CandleRow[]) {
  const candles: { time: UTCTimestamp; open: number; high: number; low: number; close: number }[] = [];
  const volume: { time: UTCTimestamp; value: number; color: string }[] = [];
  let last = -Infinity;
  for (const r of rows) {
    const time = ts(r.at);
    if (!Number.isFinite(time) || time <= last) continue;
    last = time;
    const [open, close] = [Number(r.open), Number(r.close)];
    candles.push({ time, open, high: Number(r.high), low: Number(r.low), close });
    volume.push({ time, value: Number(r.volume), color: close >= open ? "rgba(52,211,153,0.4)" : "rgba(248,113,113,0.4)" });
  }
  return { candles, volume };
}

/** Exponential moving average of closes; starts once `period` closes exist (seeded by their mean). */
export function ema(points: readonly { time: UTCTimestamp; close: number }[], period: number) {
  const out: { time: UTCTimestamp; value: number }[] = [];
  if (points.length < period) return out;
  const k = 2 / (period + 1);
  let value = points.slice(0, period).reduce((s, p) => s + p.close, 0) / period;
  out.push({ time: points[period - 1]!.time, value });
  for (const p of points.slice(period)) {
    value = p.close * k + value * (1 - k);
    out.push({ time: p.time, value });
  }
  return out;
}

/** Buys below the bar, sells above, for this symbol's fills inside the candles' time span. */
export function markers(fills: readonly FillRow[], symbol: string, from: number, to: number) {
  return fills
    .filter((f) => f.symbol === symbol)
    .map((f) => ({ f, time: ts(f.at) }))
    .filter(({ time }) => time >= from && time <= to)
    .sort((a, b) => a.time - b.time)
    .map(({ f, time }) =>
      f.side === "buy"
        ? { time, position: "belowBar" as const, shape: "arrowUp" as const, color: "#34d399", text: `Buy ${f.quantity} @ ${f.price}` }
        : { time, position: "aboveBar" as const, shape: "arrowDown" as const, color: "#f87171", text: `Sell ${f.quantity} @ ${f.price}` },
    );
}

/** Cumulative size at each level, outward from the best price, for the depth bars. */
export function depth(levels: readonly Level[]): { price: string; size: string; total: number }[] {
  let total = 0;
  return levels.map((l) => {
    total += Number(l.size);
    return { ...l, total };
  });
}
