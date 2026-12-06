import type { Metadata } from "next";
import { Suspense } from "react";

import { GoalsLoader } from "@/components/goals/goals-loader";
import { AppShell } from "@/components/layout/app-shell";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = { title: "Goals & risk" };

export default function GoalsPage() {
  return (
    <AppShell activeHref="/settings/goals">
      <header className="mb-8">
        <h1 className="text-2xl font-semibold tracking-tight">Goals &amp; risk</h1>
        <p className="mt-1 text-sm text-zinc-400">
          Your target and the drawdown you can stomach. Hard caps in the engine apply whatever you choose.
        </p>
      </header>
      <Suspense fallback={<Skeleton className="h-96 w-full" />}>
        <GoalsLoader />
      </Suspense>
    </AppShell>
  );
}
