"use client";

import { LineSeries, createChart, type UTCTimestamp } from "lightweight-charts";
import { useEffect, useRef } from "react";

export interface EquityPoint {
  at: string;
  equity: string;
}

/** Equity strings → chart points with strictly rising times (numbers for drawing only: ADR 0002). */
export function toLine(points: readonly EquityPoint[]): { time: UTCTimestamp; value: number }[] {
  const out: { time: UTCTimestamp; value: number }[] = [];
  let last = -Infinity;
  for (const p of points) {
    const time = Math.floor(Date.parse(p.at) / 1000);
    if (!Number.isFinite(time) || time <= last) continue;
    last = time;
    out.push({ time: time as UTCTimestamp, value: Number(p.equity) });
  }
  return out;
}

/** The stitched out-of-sample equity curve of a walk-forward run. */
export function BacktestChart({ points, label }: { points: readonly EquityPoint[]; label: string }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!box.current) return undefined;
    const chart = createChart(box.current, {
      autoSize: true,
      layout: { background: { color: "transparent" }, textColor: "#a1a1aa", attributionLogo: false },
      grid: { vertLines: { color: "#27272a" }, horzLines: { color: "#27272a" } },
      timeScale: { borderColor: "#3f3f46" },
      rightPriceScale: { borderColor: "#3f3f46" },
    });
    chart.addSeries(LineSeries, { color: "#34d399", lineWidth: 2, title: "Out-of-sample" }).setData(toLine(points));
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [points]);
  return <div ref={box} className="h-72 w-full" role="img" aria-label={`Out-of-sample equity of ${label}`} />;
}
