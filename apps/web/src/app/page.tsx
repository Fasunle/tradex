import { Suspense } from "react";

import { FundingNotice } from "@/components/capital/funding-notice";
import { AppShell } from "@/components/layout/app-shell";
import { HistorySection, PortfolioSection } from "@/components/portfolio/overview-sections";
import { SystemStatusLoader } from "@/components/status/system-status-loader";
import { Skeleton } from "@/components/ui/skeleton";

export default function OverviewPage() {
  return (
    <AppShell activeHref="/">
      <header className="mb-8">
        <h1 className="text-2xl font-semibold tracking-tight">Overview</h1>
        <p className="mt-1 text-sm text-zinc-400">Paper trading. Numbers come from the engine&apos;s latest state.</p>
      </header>
      <Suspense fallback={null}>
        <FundingNotice />
      </Suspense>
      <div className="flex flex-col gap-6">
        <Suspense fallback={<Skeleton className="h-40 w-full" />}>
          <PortfolioSection />
        </Suspense>
        <Suspense fallback={<Skeleton className="h-96 w-full" />}>
          <HistorySection />
        </Suspense>
        <div className="grid gap-6 lg:grid-cols-2">
          <Suspense fallback={<Skeleton className="h-28 w-full" />}>
            <SystemStatusLoader />
          </Suspense>
        </div>
      </div>
    </AppShell>
  );
}
