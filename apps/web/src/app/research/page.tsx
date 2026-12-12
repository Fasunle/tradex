import type { Metadata } from "next";
import { Suspense } from "react";

import { AppShell } from "@/components/layout/app-shell";
import { ResearchOverview } from "@/components/research/research-sections";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = { title: "Research" };

export default function ResearchPage() {
  return (
    <AppShell activeHref="/research">
      <header className="mb-8">
        <h1 className="text-2xl font-semibold tracking-tight">Research</h1>
        <p className="mt-1 text-sm text-zinc-400">Claude&apos;s reports with their sources, and how well past calls worked.</p>
      </header>
      <Suspense fallback={<Skeleton className="h-40 w-full" />}>
        <ResearchOverview />
      </Suspense>
    </AppShell>
  );
}
