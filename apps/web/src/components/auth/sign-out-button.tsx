"use client";

import type { TradexClient } from "@tradex/api-client";
import { useRouter } from "next/navigation";

import { Button } from "@/components/ui/button";
import { browserApi } from "@/lib/commands";

/** Ends the session on the server, then goes to the login page. */
export function SignOutButton({ api }: { api?: TradexClient }) {
  const router = useRouter();

  async function signOut() {
    await (api ?? browserApi()).POST("/auth/logout");
    router.replace("/login");
    router.refresh();
  }

  return (
    <Button variant="ghost" size="sm" onClick={signOut} className="w-full justify-start text-zinc-400">
      Sign out
    </Button>
  );
}
