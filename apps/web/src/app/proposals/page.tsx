import type { Metadata } from "next";
import { Suspense } from "react";

import { AppShell } from "@/components/layout/app-shell";
import { ProposalInbox } from "@/components/proposals/proposal-sections";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = { title: "Proposals" };

export default function ProposalsPage() {
  return (
    <AppShell activeHref="/proposals">
      <header className="mb-8">
        <h1 className="text-2xl font-semibold tracking-tight">Proposals</h1>
        <p className="mt-1 text-sm text-zinc-400">
          Trades the bots want to make. Every approved trade still goes through the risk gate.
        </p>
      </header>
      <Suspense fallback={<Skeleton className="h-40 w-full" />}>
        <ProposalInbox />
      </Suspense>
    </AppShell>
  );
}
