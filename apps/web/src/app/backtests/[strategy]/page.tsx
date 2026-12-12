import type { Metadata } from "next";
import { Suspense } from "react";

import { BacktestFromParams } from "@/components/backtests/backtest-sections";
import { AppShell } from "@/components/layout/app-shell";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = { title: "Backtest" };

export default async function BacktestPage({ params }: { params: Promise<{ strategy: string }> }) {
  const { strategy } = await params;
  return (
    <AppShell activeHref="/backtests">
      <header className="mb-6">
        <h1 className="text-2xl font-semibold tracking-tight">{decodeURIComponent(strategy)}</h1>
      </header>
      <Suspense fallback={<Skeleton className="h-80 w-full" />}>
        <BacktestFromParams params={params} />
      </Suspense>
    </AppShell>
  );
}
