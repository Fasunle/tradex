import type { Metadata } from "next";
import { Suspense } from "react";

import { CapitalSection } from "@/components/capital/capital-section";
import { AppShell } from "@/components/layout/app-shell";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = { title: "Capital & payouts" };

export default function CapitalPage() {
  return (
    <AppShell activeHref="/capital">
      <header className="mb-8">
        <h1 className="text-2xl font-semibold tracking-tight">Capital & payouts</h1>
        <p className="mt-1 text-sm text-zinc-400">Trading capital, the vault and what you have taken out. Deposits never count as profit.</p>
      </header>
      <Suspense fallback={<Skeleton className="h-40 w-full" />}>
        <CapitalSection />
      </Suspense>
    </AppShell>
  );
}
