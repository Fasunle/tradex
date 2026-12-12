import type { Metadata } from "next";
import { Suspense } from "react";

import { BacktestsOverview } from "@/components/backtests/backtest-sections";
import { AppShell } from "@/components/layout/app-shell";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = { title: "Backtests" };

export default function BacktestsPage() {
  return (
    <AppShell activeHref="/backtests">
      <header className="mb-8">
        <h1 className="text-2xl font-semibold tracking-tight">Backtests</h1>
        <p className="mt-1 text-sm text-zinc-400">
          The latest walk-forward per strategy: tuned on the past, judged on windows it never saw.
        </p>
      </header>
      <Suspense fallback={<Skeleton className="h-40 w-full" />}>
        <BacktestsOverview />
      </Suspense>
    </AppShell>
  );
}
