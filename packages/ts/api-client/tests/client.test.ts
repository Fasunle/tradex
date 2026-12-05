import { describe, expect, it } from "vitest";

import { createTradexClient, getReadiness } from "../src/index";

function fakeFetch(status: number, body: unknown): typeof fetch {
  return async (input: RequestInfo | URL) => {
    const url = input instanceof Request ? input.url : String(input);
    expect(url).toBe("http://api.test/ready");
    return new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  };
}

describe("createTradexClient", () => {
  it("strips trailing slashes from the base URL", async () => {
    const client = createTradexClient({
      baseUrl: "http://api.test///",
      fetch: fakeFetch(200, { status: "ok", checks: {} }),
    });
    await expect(getReadiness(client)).resolves.toEqual({ status: "ok", checks: {} });
  });

  it("rejects URLs without http(s)", () => {
    expect(() => createTradexClient({ baseUrl: "api.test" })).toThrow(/Invalid API base URL/);
  });

  it("works with the global fetch when none is given", () => {
    expect(createTradexClient({ baseUrl: "http://api.test" })).toHaveProperty("GET");
  });
});

describe("getReadiness", () => {
  it("returns the body when everything is ready", async () => {
    const body = { status: "ok", checks: { database: true, redis: true } };
    const client = createTradexClient({ baseUrl: "http://api.test", fetch: fakeFetch(200, body) });
    await expect(getReadiness(client)).resolves.toEqual(body);
  });

  it("returns the degraded body on 503", async () => {
    const body = { status: "degraded", checks: { database: true, redis: false } };
    const client = createTradexClient({ baseUrl: "http://api.test", fetch: fakeFetch(503, body) });
    await expect(getReadiness(client)).resolves.toEqual(body);
  });

  it("throws on a 503 with an unexpected body", async () => {
    const client = createTradexClient({
      baseUrl: "http://api.test",
      fetch: fakeFetch(503, { detail: "boom" }),
    });
    await expect(getReadiness(client)).rejects.toThrow(/HTTP 503/);
  });

  it("throws on other errors", async () => {
    const client = createTradexClient({ baseUrl: "http://api.test", fetch: fakeFetch(500, null) });
    await expect(getReadiness(client)).rejects.toThrow(/HTTP 500/);
  });
});
