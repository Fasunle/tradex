"use client";

import { LineSeries, createChart, type UTCTimestamp } from "lightweight-charts";
import { useEffect, useRef } from "react";

export interface DayValue {
  day: string;
  value: string;
}

/** Trailing 30-day Sharpe over time (numbers for drawing only: ADR 0002). */
export function RollingSharpeChart({ points }: { points: readonly DayValue[] }) {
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
    chart
      .addSeries(LineSeries, { color: "#60a5fa", lineWidth: 2, title: "Sharpe (30d)" })
      .setData(points.map((p) => ({ time: (Date.parse(`${p.day}T00:00:00Z`) / 1000) as UTCTimestamp, value: Number(p.value) })));
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [points]);
  return <div ref={box} className="h-56 w-full" role="img" aria-label="Rolling 30-day Sharpe ratio" />;
}
