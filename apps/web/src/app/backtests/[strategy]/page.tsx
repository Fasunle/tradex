import type { Metadata } from "next";
import { Suspense } from "react";

import { BacktestFromParams } from "@/components/backtests/backtest-sections";
import { AppShell } from "@/components/layout/app-shell";
import { ParamHeading } from "@/components/layout/param-heading";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = { title: "Backtest" };

export default function BacktestPage({ params }: { params: Promise<{ strategy: string }> }) {
  return (
    <AppShell activeHref="/backtests">
      <header className="mb-6">
        <Suspense fallback={<Skeleton className="h-8 w-48" />}>
          <ParamHeading params={params} title={({ strategy }) => decodeURIComponent(strategy)} />
        </Suspense>
      </header>
      <Suspense fallback={<Skeleton className="h-80 w-full" />}>
        <BacktestFromParams params={params} />
      </Suspense>
    </AppShell>
  );
}
