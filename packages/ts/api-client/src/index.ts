/**
 * Typed client for the Tradex API.
 *
 * Types come from `schema.ts`, generated from the FastAPI OpenAPI schema
 * (`pnpm generate:api-client` at the repo root). Never edit `schema.ts` by hand.
 */
import createClient, { type Client } from "openapi-fetch";

import type { components, paths } from "./schema";

export type { components, paths };
export type TradexClient = Client<paths>;
export type ReadyStatus = components["schemas"]["ReadyOut"];

export interface ClientOptions {
  /** Base URL of the API, e.g. http://127.0.0.1:8000 */
  baseUrl: string;
  /** Custom fetch (tests, Next.js server fetch with caching options). */
  fetch?: typeof globalThis.fetch;
}

export function createTradexClient(options: ClientOptions): TradexClient {
  const baseUrl = options.baseUrl.replace(/\/+$/, "");
  if (!/^https?:\/\//.test(baseUrl)) {
    throw new Error(`Invalid API base URL: "${options.baseUrl}"`);
  }
  return createClient<paths>(options.fetch ? { baseUrl, fetch: options.fetch } : { baseUrl });
}

/**
 * Readiness of the backend and its dependencies.
 * Returns the body for both 200 (ok) and 503 (degraded); throws only if the API is unreachable
 * or answers with something unexpected.
 */
export async function getReadiness(client: TradexClient): Promise<ReadyStatus> {
  const { data, error, response } = await client.GET("/ready");
  if (data) return data;
  if (response.status === 503 && isReadyStatus(error)) return error;
  throw new Error(`Unexpected /ready response: HTTP ${response.status}`);
}

function isReadyStatus(value: unknown): value is ReadyStatus {
  return (
    typeof value === "object" &&
    value !== null &&
    "status" in value &&
    "checks" in value &&
    typeof (value as { checks: unknown }).checks === "object"
  );
}

export * from "./session";
