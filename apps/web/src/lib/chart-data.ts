/**
 * History rows → chart series. This is the one place money strings become numbers, and only
 * for drawing (ADR 0002): cards and tables keep the API's Decimal strings.
 */
import type { UTCTimestamp } from "lightweight-charts";

export interface HistoryPoint {
  at: string;
  equity: string;
  growth: string;
  benchmark?: string | null;
  drawdown: string;
}

export interface Point {
  time: UTCTimestamp;
  value: number;
}

export interface Series {
  growth: Point[];
  benchmark: Point[];
  drawdown: Point[];
}

export function toSeries(points: readonly HistoryPoint[]): Series {
  const out: Series = { growth: [], benchmark: [], drawdown: [] };
  let last = -Infinity;
  for (const p of points) {
    const time = Math.floor(Date.parse(p.at) / 1000);
    if (!Number.isFinite(time) || time <= last) continue; // the chart needs strictly rising times
    last = time;
    const t = time as UTCTimestamp;
    out.growth.push({ time: t, value: Number(p.growth) });
    if (p.benchmark != null) out.benchmark.push({ time: t, value: Number(p.benchmark) });
    out.drawdown.push({ time: t, value: 0 - Number(p.drawdown) * 100 }); // 0 - x: never -0
  }
  return out;
}
