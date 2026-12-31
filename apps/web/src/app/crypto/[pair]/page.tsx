import type { Metadata } from "next";
import { Suspense } from "react";

import { CryptoFromParams } from "@/components/crypto/crypto-sections";
import { AppShell } from "@/components/layout/app-shell";
import { ParamHeading } from "@/components/layout/param-heading";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = { title: "Crypto" };

export default function CryptoSymbolPage({ params }: { params: Promise<{ pair: string }> }) {
  return (
    <AppShell activeHref="/crypto">
      <header className="mb-6">
        <Suspense fallback={<Skeleton className="h-8 w-48" />}>
          <ParamHeading params={params} title={({ pair }) => decodeURIComponent(pair).replace("-", "/")} />
        </Suspense>
      </header>
      <Suspense fallback={<Skeleton className="h-96 w-full" />}>
        <CryptoFromParams params={params} />
      </Suspense>
    </AppShell>
  );
}
