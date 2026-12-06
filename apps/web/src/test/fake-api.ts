import { createBrowserClient, type TradexClient } from "@tradex/api-client";

export interface Call {
  method: string;
  path: string;
  query: string;
  headers: Headers;
  body: unknown;
}

type Reply = { status: number; body?: unknown } | ((call: Call) => { status: number; body?: unknown });

/**
 * A typed API client backed by canned replies, keyed "METHOD /path". Records every call
 * (headers included) so tests can check CSRF and idempotency headers.
 */
export function fakeApi(routes: Record<string, Reply | Reply[]>, csrf = "csrf-1") {
  const calls: Call[] = [];
  const used: Record<string, number> = {};
  const api: TradexClient = createBrowserClient({
    baseUrl: "http://dash.test/api",
    csrfToken: () => csrf,
    fetch: async (input) => {
      const req = input as Request;
      const url = new URL(req.url);
      const path = url.pathname.replace(/^\/api/, "");
      const text = req.method === "GET" ? "" : await req.text();
      const call: Call = {
        method: req.method,
        path,
        query: url.search,
        headers: req.headers,
        body: text ? JSON.parse(text) : undefined,
      };
      calls.push(call);
      const key = `${req.method} ${path}`;
      const entry = routes[key];
      if (entry === undefined) throw new Error(`unexpected call ${key}`);
      const n = used[key] ?? 0;
      used[key] = n + 1;
      const reply = Array.isArray(entry) ? entry[Math.min(n, entry.length - 1)] : entry;
      const { status, body } = typeof reply === "function" ? reply(call) : reply!;
      return new Response(status === 204 ? null : JSON.stringify(body ?? {}), {
        status,
        headers: { "Content-Type": "application/json" },
      });
    },
  });
  return { api, calls };
}
