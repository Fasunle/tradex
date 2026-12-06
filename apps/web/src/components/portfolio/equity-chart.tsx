"use client";

import { AreaSeries, LineSeries, createChart } from "lightweight-charts";
import { useEffect, useRef } from "react";

import type { Series } from "@/lib/chart-data";

/** Equity (returns excluding deposits) vs the benchmark, with drawdown in a second pane. */
export function EquityChart({ series, benchmark }: { series: Series; benchmark: string }) {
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
    chart.addSeries(LineSeries, { color: "#34d399", lineWidth: 2, title: "Portfolio" }).setData(series.growth);
    chart
      .addSeries(LineSeries, { color: "#a1a1aa", lineWidth: 1, title: benchmark })
      .setData(series.benchmark);
    chart
      .addSeries(
        AreaSeries,
        { lineColor: "#f87171", topColor: "rgba(248,113,113,0.05)", bottomColor: "rgba(248,113,113,0.3)", title: "Drawdown %" },
        1,
      )
      .setData(series.drawdown);
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [series, benchmark]);

  return <div ref={box} className="h-80 w-full" role="img" aria-label={`Equity vs ${benchmark} and drawdown`} />;
}
