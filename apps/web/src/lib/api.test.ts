import { loadSystemStatus } from "./api";

function respond(status: number, body: unknown): typeof fetch {
  return async () =>
    new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

describe("loadSystemStatus", () => {
  it("maps a healthy backend to ok", async () => {
    const status = await loadSystemStatus(respond(200, { status: "ok", checks: { database: true } }));
    expect(status).toEqual({ kind: "ok", checks: { database: true } });
  });

  it("maps a 503 to degraded", async () => {
    const status = await loadSystemStatus(
      respond(503, { status: "degraded", checks: { database: true, redis: false } }),
    );
    expect(status).toEqual({ kind: "degraded", checks: { database: true, redis: false } });
  });

  it("maps network errors to unreachable", async () => {
    const status = await loadSystemStatus(async () => {
      throw new TypeError("fetch failed");
    });
    expect(status).toEqual({ kind: "unreachable", message: "fetch failed" });
  });

  it("handles non-Error throws", async () => {
    const status = await loadSystemStatus(async () => {
      throw "boom";
    });
    expect(status).toEqual({ kind: "unreachable", message: "boom" });
  });

  it("uses a no-store fetch by default", async () => {
    const original = globalThis.fetch;
    let seenCache: RequestCache | undefined;
    globalThis.fetch = (async (_input: RequestInfo | URL, init?: RequestInit) => {
      seenCache = init?.cache;
      return new Response(JSON.stringify({ status: "ok", checks: {} }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }) as typeof fetch;
    try {
      await expect(loadSystemStatus()).resolves.toEqual({ kind: "ok", checks: {} });
      expect(seenCache).toBe("no-store");
    } finally {
      globalThis.fetch = original;
    }
  });
});
