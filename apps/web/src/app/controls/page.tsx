import type { Metadata } from "next";
import { Suspense } from "react";

import { ControlsSection } from "@/components/controls/controls-section";
import { AppShell } from "@/components/layout/app-shell";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = { title: "Controls" };

export default function ControlsPage() {
  return (
    <AppShell activeHref="/controls">
      <header className="mb-8">
        <h1 className="text-2xl font-semibold tracking-tight">Controls</h1>
        <p className="mt-1 text-sm text-zinc-400">Kill switch and recovery. Halting never needs a code; re-arming does.</p>
      </header>
      <Suspense fallback={<Skeleton className="h-40 w-full" />}>
        <ControlsSection />
      </Suspense>
    </AppShell>
  );
}
