import type { ReactNode } from "react";

import { ReauthProvider } from "@/components/auth/reauth-provider";
import { SignOutButton } from "@/components/auth/sign-out-button";
import { NAV_ITEMS } from "@/lib/navigation";

import { Sidebar } from "./sidebar";

interface AppShellProps {
  children: ReactNode;
  activeHref?: string;
}

/**
 * Page frame: brand, paper-trading badge, sidebar navigation, sign-out and the main content area.
 * The re-authentication prompt lives here so any page can ask for a fresh code.
 */
export function AppShell({ children, activeHref = "/" }: AppShellProps) {
  return (
    <div className="flex min-h-screen bg-zinc-950 text-zinc-100">
      <aside className="hidden w-60 shrink-0 border-r border-zinc-800 p-4 md:block">
        <div className="mb-6 flex items-center justify-between px-3">
          <span className="text-lg font-semibold tracking-tight">Tradex</span>
          <span className="rounded bg-amber-500/15 px-2 py-0.5 text-xs font-medium text-amber-400">
            PAPER
          </span>
        </div>
        <Sidebar items={NAV_ITEMS} activeHref={activeHref} />
        <div className="mt-6 border-t border-zinc-800 pt-4">
          <SignOutButton />
        </div>
      </aside>
      <main className="flex-1 p-6 md:p-10">
        <ReauthProvider>{children}</ReauthProvider>
      </main>
    </div>
  );
}
