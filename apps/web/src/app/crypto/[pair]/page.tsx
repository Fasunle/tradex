import type { Metadata } from "next";
import { Suspense } from "react";

import { CryptoFromParams } from "@/components/crypto/crypto-sections";
import { AppShell } from "@/components/layout/app-shell";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = { title: "Crypto" };

export default async function CryptoSymbolPage({ params }: { params: Promise<{ pair: string }> }) {
  const { pair } = await params;
  return (
    <AppShell activeHref="/crypto">
      <header className="mb-6">
        <h1 className="text-2xl font-semibold tracking-tight">{decodeURIComponent(pair).replace("-", "/")}</h1>
      </header>
      <Suspense fallback={<Skeleton className="h-96 w-full" />}>
        <CryptoFromParams params={params} />
      </Suspense>
    </AppShell>
  );
}
