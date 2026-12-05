import Link from "next/link";

import type { NavItem } from "@/lib/navigation";

interface SidebarProps {
  items: readonly NavItem[];
  activeHref: string;
}

export function Sidebar({ items, activeHref }: SidebarProps) {
  return (
    <nav aria-label="Main" className="flex flex-col gap-1">
      {items.map((item) =>
        item.availableFrom ? (
          <span
            key={item.href}
            aria-disabled="true"
            className="flex items-center justify-between rounded-md px-3 py-2 text-sm text-zinc-500"
          >
            {item.label}
            <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] uppercase tracking-wide">
              {item.availableFrom}
            </span>
          </span>
        ) : (
          <Link
            key={item.href}
            href={item.href}
            aria-current={item.href === activeHref ? "page" : undefined}
            className="rounded-md px-3 py-2 text-sm text-zinc-200 hover:bg-zinc-800 aria-[current=page]:bg-zinc-800 aria-[current=page]:font-medium"
          >
            {item.label}
          </Link>
        ),
      )}
    </nav>
  );
}
