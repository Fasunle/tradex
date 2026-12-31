import type { Metadata } from "next";
import { Suspense } from "react";

import { BotFromParams } from "@/components/bots/bot-sections";
import { AppShell } from "@/components/layout/app-shell";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = { title: "Bot" };

export default function BotPage({ params }: { params: Promise<{ id: string }> }) {
  return (
    <AppShell activeHref="/bots">
      <Suspense fallback={<Skeleton className="h-60 w-full" />}>
        <BotFromParams params={params} />
      </Suspense>
    </AppShell>
  );
}
