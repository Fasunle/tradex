import { Suspense } from "react";

import { AppShell } from "@/components/layout/app-shell";
import { SystemStatusLoader } from "@/components/status/system-status-loader";

export default function OverviewPage() {
  return (
    <AppShell activeHref="/">
      <header className="mb-8">
        <h1 className="text-2xl font-semibold tracking-tight">Overview</h1>
        <p className="mt-1 text-sm text-zinc-400">
          Paper trading. Portfolio, bots and analytics appear here as they are built.
        </p>
      </header>
      <div className="grid gap-6 lg:grid-cols-2">
        <Suspense
          fallback={<div className="h-28 animate-pulse rounded-lg border border-zinc-800 bg-zinc-900" />}
        >
          <SystemStatusLoader />
        </Suspense>
      </div>
    </AppShell>
  );
}
