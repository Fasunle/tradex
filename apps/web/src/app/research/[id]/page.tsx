import type { Metadata } from "next";
import { Suspense } from "react";

import { AppShell } from "@/components/layout/app-shell";
import { ReportFromParams } from "@/components/research/research-sections";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = { title: "Research report" };

export default function ReportPage({ params }: { params: Promise<{ id: string }> }) {
  return (
    <AppShell activeHref="/research">
      <Suspense fallback={<Skeleton className="h-60 w-full" />}>
        <ReportFromParams params={params} />
      </Suspense>
    </AppShell>
  );
}
