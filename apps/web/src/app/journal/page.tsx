import type { Metadata } from "next";
import { Suspense } from "react";

import { JournalFromSearch } from "@/components/journal/journal-sections";
import { AppShell } from "@/components/layout/app-shell";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = { title: "Journal" };

export default function JournalPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  return (
    <AppShell activeHref="/journal">
      <header className="mb-8">
        <h1 className="text-2xl font-semibold tracking-tight">Trade journal</h1>
        <p className="mt-1 text-sm text-zinc-400">Every trade, won or lost, and every buy that never happened, with the reason and the market at that moment.</p>
      </header>
      <Suspense fallback={<Skeleton className="h-60 w-full" />}>
        <JournalFromSearch searchParams={searchParams} />
      </Suspense>
    </AppShell>
  );
}
