import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { AppShell } from "@/components/layout/app-shell";
import { ProposalFromParams } from "@/components/proposals/proposal-sections";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = { title: "Proposal" };

export default function ProposalPage({ params }: { params: Promise<{ id: string }> }) {
  return (
    <AppShell activeHref="/proposals">
      <Link href="/proposals" className="mb-6 inline-block text-sm text-zinc-400 hover:text-zinc-200">
        ← All proposals
      </Link>
      <Suspense fallback={<Skeleton className="h-96 w-full" />}>
        <ProposalFromParams params={params} />
      </Suspense>
    </AppShell>
  );
}
