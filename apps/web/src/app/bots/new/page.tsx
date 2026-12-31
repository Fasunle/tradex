import type { Metadata } from "next";
import { Suspense } from "react";

import { NewBot } from "@/components/bots/bot-sections";
import { FundingNotice } from "@/components/capital/funding-notice";
import { AppShell } from "@/components/layout/app-shell";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = { title: "New bot" };

export default function NewBotPage() {
  return (
    <AppShell activeHref="/bots">
      <header className="mb-8">
        <h1 className="text-2xl font-semibold tracking-tight">New bot</h1>
        <p className="mt-1 text-sm text-zinc-400">It starts paused at L1 (it proposes, you approve). A non-zero allocation asks for a code.</p>
      </header>
      <Suspense fallback={null}>
        <FundingNotice />
      </Suspense>
      <Suspense fallback={<Skeleton className="h-60 w-full" />}>
        <NewBot />
      </Suspense>
    </AppShell>
  );
}
