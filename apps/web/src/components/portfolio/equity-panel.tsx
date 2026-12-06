"use client";

import type { TradexClient } from "@tradex/api-client";
import { useMemo, useState } from "react";

import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { toSeries } from "@/lib/chart-data";
import { browserApi } from "@/lib/commands";
import { formatPct } from "@/lib/format";
import type { History, HistoryRange } from "@/lib/server-api";

import { EquityChart } from "./equity-chart";

const RANGES: { value: HistoryRange; label: string }[] = [
  { value: "1w", label: "1W" },
  { value: "1m", label: "1M" },
  { value: "3m", label: "3M" },
  { value: "1y", label: "1Y" },
  { value: "all", label: "All" },
];

interface EquityPanelProps {
  initial: History;
  api?: TradexClient;
}

export function EquityPanel({ initial, api }: EquityPanelProps) {
  const [history, setHistory] = useState(initial);
  const [error, setError] = useState<string | null>(null);
  const series = useMemo(() => toSeries(history.points), [history]);

  async function choose(range: string) {
    const { data } = await (api ?? browserApi()).GET("/portfolio/history", {
      params: { query: { range: range as HistoryRange } },
    });
    if (data) {
      setHistory(data);
      setError(null);
    } else {
      setError("Couldn't load that range.");
    }
  }

  const s = history.summary;
  return (
    <section aria-label="Equity history" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="text-sm text-zinc-400">
          Return excl. deposits{" "}
          <span className="font-medium text-zinc-100">{formatPct(s.return_ex_deposits, 2, { signed: true })}</span>
          {" · "}Max drawdown <span className="font-medium text-zinc-100">{formatPct(s.max_drawdown, 2)}</span>
          {" · "}Now <span className="font-medium text-zinc-100">{formatPct(s.current_drawdown, 2)}</span> below peak
        </div>
        <Tabs value={history.range} onValueChange={choose}>
          <TabsList>
            {RANGES.map((r) => (
              <TabsTrigger key={r.value} value={r.value}>
                {r.label}
              </TabsTrigger>
            ))}
          </TabsList>
        </Tabs>
      </div>
      {error ? (
        <p role="alert" className="text-sm text-red-400">
          {error}
        </p>
      ) : null}
      {history.points.length === 0 ? (
        <p className="text-sm text-zinc-400">
          No equity history yet. The engine records a point every 5 minutes while it runs.
        </p>
      ) : (
        <EquityChart series={series} benchmark={history.benchmark_symbol} />
      )}
    </section>
  );
}
