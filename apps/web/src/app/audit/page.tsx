import type { Metadata } from "next";
import { Suspense } from "react";

import { AuditFromSearch } from "@/components/audit/audit-section";
import { AppShell } from "@/components/layout/app-shell";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = { title: "Audit log" };

export default function AuditPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  return (
    <AppShell activeHref="/audit">
      <header className="mb-8">
        <h1 className="text-2xl font-semibold tracking-tight">Audit log</h1>
        <p className="mt-1 text-sm text-zinc-400">Every login, command and money movement, hash-chained so tampering shows.</p>
      </header>
      <Suspense fallback={<Skeleton className="h-40 w-full" />}>
        <AuditFromSearch searchParams={searchParams} />
      </Suspense>
    </AppShell>
  );
}
