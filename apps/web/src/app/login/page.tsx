import type { Metadata } from "next";
import { Suspense } from "react";

import { LoginFromSearch, type SearchParams } from "@/components/auth/login-from-search";

export const metadata: Metadata = { title: "Sign in" };

export default function LoginPage({ searchParams }: { searchParams: SearchParams }) {
  return (
    <main className="flex min-h-screen items-center justify-center bg-zinc-950 p-6 text-zinc-100">
      <div className="w-full max-w-sm rounded-lg border border-zinc-800 bg-zinc-900/60 p-6">
        <h1 className="mb-1 text-xl font-semibold tracking-tight">Tradex</h1>
        <p className="mb-6 text-sm text-zinc-400">Sign in with your password and authenticator code.</p>
        <Suspense fallback={null}>
          <LoginFromSearch searchParams={searchParams} />
        </Suspense>
      </div>
    </main>
  );
}
