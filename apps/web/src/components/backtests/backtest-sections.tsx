import Link from "next/link";

import { Failed } from "@/components/layout/section";
import { loadBacktest, loadBacktests } from "@/lib/server-api";

import { BacktestsTable, BacktestView, HOW_TO } from "./backtests";

/** Async server component: the latest walk-forward per strategy. */
export async function BacktestsOverview({ load = loadBacktests }: { load?: typeof loadBacktests }) {
  const result = await load();
  return result.ok ? <BacktestsTable runs={result.data} /> : <Failed what="backtests" detail={result.detail} />;
}

/** Async server component: one strategy's latest walk-forward. */
export async function BacktestDetail({ strategy, load = loadBacktest }: { strategy: string; load?: typeof loadBacktest }) {
  const result = await load(strategy);
  if (result.ok) return <BacktestView run={result.data} />;
  if (result.status === 404 || result.status === 422) {
    return (
      <p className="text-sm text-zinc-400">
        No walk-forward for {strategy}. {HOW_TO}{" "}
        <Link href="/backtests" className="underline underline-offset-4">
          All backtests
        </Link>
      </p>
    );
  }
  return <Failed what="the backtest" detail={result.detail} />;
}

/** Async server component: the `[strategy]` param into `BacktestDetail`. */
export async function BacktestFromParams({ params }: { params: Promise<{ strategy: string }> }) {
  const { strategy } = await params;
  return <BacktestDetail strategy={decodeURIComponent(strategy)} />;
}
