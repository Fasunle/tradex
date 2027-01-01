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
  { label: "Bots", href: "/bots" },
  { label: "Proposals", href: "/proposals" },
  { label: "Crypto", href: "/crypto" },
  { label: "Analytics", href: "/analytics" },
  { label: "Journal", href: "/journal" },
  { label: "Backtests", href: "/backtests" },
  { label: "Research", href: "/research" },
  { label: "Capital & payouts", href: "/capital" },
  { label: "Goals & risk", href: "/settings/goals" },
  { label: "Controls", href: "/controls" },
  { label: "Audit log", href: "/audit" },
];
