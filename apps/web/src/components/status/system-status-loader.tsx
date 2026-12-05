import { loadSystemStatus } from "@/lib/api";

import { SystemStatusCard } from "./system-status";

/** Async server component: fetches readiness on each request and renders the card. */
export async function SystemStatusLoader({ load = loadSystemStatus }: { load?: typeof loadSystemStatus }) {
  const status = await load();
  return <SystemStatusCard status={status} />;
}
