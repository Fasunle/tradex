/**
 * Dashboard sections (ai-docs/02 §3.8–3.9, doc 04 §7, doc 09).
 * `availableFrom` marks sections that are planned but not built yet; they render disabled.
 */
export interface NavItem {
  label: string;
  href: string;
  availableFrom?: string;
}

export const NAV_ITEMS: readonly NavItem[] = [
  { label: "Overview", href: "/" },
  { label: "Bots", href: "/bots", availableFrom: "Day 12" },
  { label: "Proposals", href: "/proposals", availableFrom: "Day 11" },
  { label: "Crypto", href: "/crypto", availableFrom: "Day 12" },
  { label: "Analytics", href: "/analytics", availableFrom: "Day 12" },
  { label: "Research", href: "/research", availableFrom: "Day 12" },
  { label: "Capital & payouts", href: "/capital", availableFrom: "Day 12" },
  { label: "Settings", href: "/settings", availableFrom: "Day 11" },
];
