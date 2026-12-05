import { createTradexClient, getReadiness, type ReadyStatus } from "@tradex/api-client";

import { apiBaseUrl } from "./env";

export type SystemStatus =
  | { kind: "ok" | "degraded"; checks: Record<string, boolean> }
  | { kind: "unreachable"; message: string };

/** Fetch backend readiness for the dashboard. Never throws: failures become a status to display. */
export async function loadSystemStatus(
  fetchImpl: typeof fetch = (input, init) => fetch(input, { ...init, cache: "no-store" }),
): Promise<SystemStatus> {
  try {
    const client = createTradexClient({ baseUrl: apiBaseUrl(), fetch: fetchImpl });
    const ready: ReadyStatus = await getReadiness(client);
    return { kind: ready.status === "ok" ? "ok" : "degraded", checks: ready.checks };
  } catch (err) {
    return { kind: "unreachable", message: err instanceof Error ? err.message : String(err) };
  }
}
