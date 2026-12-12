import type { Metadata } from "next";
import { Suspense } from "react";

import { CryptoIndex } from "@/components/crypto/crypto-sections";
import { AppShell } from "@/components/layout/app-shell";
import { Skeleton } from "@/components/ui/skeleton";

export const metadata: Metadata = { title: "Crypto" };

export default function CryptoPage() {
  return (
    <AppShell activeHref="/crypto">
      <header className="mb-8">
        <h1 className="text-2xl font-semibold tracking-tight">Crypto</h1>
        <p className="mt-1 text-sm text-zinc-400">Candles, order book and trades, with our entries, exits and stops.</p>
      </header>
      <Suspense fallback={<Skeleton className="h-20 w-full" />}>
        <CryptoIndex />
      </Suspense>
    </AppShell>
  );
}
