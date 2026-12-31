import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { BotsOverview } from "@/components/bots/bot-sections";
import { FundingNotice } from "@/components/capital/funding-notice";
import { AppShell } from "@/components/layout/app-shell";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = { title: "Bots" };

export default function BotsPage() {
  return (
    <AppShell activeHref="/bots">
      <header className="mb-8 flex items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Bots</h1>
          <p className="mt-1 text-sm text-zinc-400">One strategy × one market × its own allocation. Every order still passes the shared risk gate.</p>
        </div>
        <Link href="/bots/new" className="text-sm underline underline-offset-4">
          New bot
        </Link>
      </header>
      <Suspense fallback={null}>
        <FundingNotice />
      </Suspense>
      <Suspense fallback={<Skeleton className="h-40 w-full" />}>
        <BotsOverview />
      </Suspense>
    </AppShell>
  );
}
