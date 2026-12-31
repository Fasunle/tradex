import type { Metadata } from "next";
import { Suspense } from "react";

import { HealthSection, MetricsFromSearch, ScoresSection } from "@/components/analytics/analytics-sections";
import { AppShell } from "@/components/layout/app-shell";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = { title: "Analytics" };

export default function AnalyticsPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  return (
    <AppShell activeHref="/analytics">
      <header className="mb-8">
        <h1 className="text-2xl font-semibold tracking-tight">Analytics</h1>
        <p className="mt-1 text-sm text-zinc-400">Which bots earn their risk, is each one behaving like its backtest, where you stand against your limits, and how the trades went.</p>
      </header>
      <div className="flex flex-col gap-12">
        <Suspense fallback={<Skeleton className="h-60 w-full" />}>
          <ScoresSection />
        </Suspense>
        <Suspense fallback={<Skeleton className="h-60 w-full" />}>
          <HealthSection />
        </Suspense>
        <Suspense fallback={<Skeleton className="h-80 w-full" />}>
          <MetricsFromSearch searchParams={searchParams} />
        </Suspense>
      </div>
    </AppShell>
  );
}
