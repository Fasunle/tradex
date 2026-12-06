/**
 * Commands from the browser (spec 010/011): the API queues them, the engine runs them every
 * 2 seconds. `waitForCommand` polls until the engine is done, so a button can show the outcome.
 */
import { createBrowserClient, type TradexClient, type components } from "@tradex/api-client";

export type Command = components["schemas"]["CommandOut"];
export type Settled = { status: string; detail: string | null };

const FINAL = new Set(["done", "failed", "expired"]);

let shared: TradexClient | null = null;

/** The browser's API client: same-origin `/api`, session cookie, CSRF header. */
export function browserApi(): TradexClient {
  shared ??= createBrowserClient();
  return shared;
}

function detailOf(command: Command): string | null {
  const error = command.result?.error;
  if (typeof error === "string") return error;
  return command.status === "expired" ? "expired before the engine picked it up" : null;
}

export interface WaitOptions {
  intervalMs?: number;
  timeoutMs?: number;
  sleep?: (ms: number) => Promise<void>;
}

/** Poll `GET /commands/{id}` until it's done, failed or expired (or we stop waiting). */
export async function waitForCommand(
  api: TradexClient,
  id: string,
  { intervalMs = 1000, timeoutMs = 30_000, sleep = (ms) => new Promise((r) => setTimeout(r, ms)) }: WaitOptions = {},
): Promise<Settled> {
  for (let waited = 0; waited <= timeoutMs; waited += intervalMs) {
    const { data } = await api.GET("/commands/{command_id}", { params: { path: { command_id: id } } });
    if (data && FINAL.has(data.status)) return { status: data.status, detail: detailOf(data) };
    await sleep(intervalMs);
  }
  return { status: "pending", detail: "the engine hasn't finished it yet (is it running?)" };
}
