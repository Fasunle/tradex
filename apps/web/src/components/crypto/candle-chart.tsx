"use client";

import { CandlestickSeries, HistogramSeries, LineSeries, createChart, createSeriesMarkers } from "lightweight-charts";
import { useEffect, useRef } from "react";

import { type CandleRow, type FillRow, ema, markers, toCandles } from "@/lib/market";

export interface StopLine {
  price: string;
  label: string;
}

interface CandleChartProps {
  rows: readonly CandleRow[];
  symbol: string;
  fills: readonly FillRow[];
  stops: readonly StopLine[];
}

/** Candles with a 20-period EMA, volume in a second pane, our fills as markers and live stops. */
export function CandleChart({ rows, symbol, fills, stops }: CandleChartProps) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!box.current) return undefined;
    const chart = createChart(box.current, {
      autoSize: true,
      layout: { background: { color: "transparent" }, textColor: "#a1a1aa", attributionLogo: false },
      grid: { vertLines: { color: "#27272a" }, horzLines: { color: "#27272a" } },
      timeScale: { borderColor: "#3f3f46", timeVisible: true },
      rightPriceScale: { borderColor: "#3f3f46" },
    });
    const { candles, volume } = toCandles(rows);
    const price = chart.addSeries(CandlestickSeries, {
      upColor: "#34d399",
      downColor: "#f87171",
      borderVisible: false,
      wickUpColor: "#34d399",
      wickDownColor: "#f87171",
    });
    price.setData(candles);
    chart.addSeries(LineSeries, { color: "#fbbf24", lineWidth: 1, title: "EMA 20" }).setData(ema(candles, 20));
    chart.addSeries(HistogramSeries, { priceFormat: { type: "volume" }, title: "Volume" }, 1).setData(volume);
    const first = candles[0]?.time ?? 0;
    const last = candles.at(-1)?.time ?? 0;
    createSeriesMarkers(price, markers(fills, symbol, first, last));
    for (const s of stops) {
      price.createPriceLine({ price: Number(s.price), color: "#f87171", lineStyle: 2, lineWidth: 1, axisLabelVisible: true, title: s.label });
    }
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [rows, symbol, fills, stops]);
  return <div ref={box} className="h-96 w-full" role="img" aria-label={`${symbol} candles with our entries, exits and stops`} />;
}
