import { describe, expect, it, vi } from "vitest";

import {
  CSRF_HEADER,
  IDEMPOTENCY_HEADER,
  REAUTH_HEADER,
  REAUTH_REQUIRED,
  createBrowserClient,
  createServerClient,
  errorDetail,
  readCookie,
  withReauth,
  type CommandHeaders,
  type Sent,
} from "../src/index";

type Seen = { url: string; method: string; headers: Headers; credentials: RequestCredentials };

function recorder(status = 200, body: unknown = {}) {
  const seen: Seen[] = [];
  const fetchImpl: typeof fetch = async (input) => {
    const req = input as Request;
    seen.push({ url: req.url, method: req.method, headers: req.headers, credentials: req.credentials });
    return new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  };
  return { seen, fetchImpl };
}

describe("readCookie", () => {
  it("finds a cookie by exact name and decodes it", () => {
    const jar = "a=1; tradex_csrf=abc%3D; tradex_csrf_x=no";
    expect(readCookie("tradex_csrf", jar)).toBe("abc=");
    expect(readCookie("missing", jar)).toBeUndefined();
    expect(readCookie("a", "")).toBeUndefined();
  });

  it("reads document.cookie when no string is given", () => {
    vi.stubGlobal("document", { cookie: "tradex_csrf=from-doc" });
    expect(readCookie("tradex_csrf")).toBe("from-doc");
    vi.unstubAllGlobals();
    expect(readCookie("tradex_csrf")).toBeUndefined(); // no document on the server
  });
});

describe("createBrowserClient", () => {
  it("sends cookies and adds the CSRF token to state-changing requests only", async () => {
    const { seen, fetchImpl } = recorder();
    const api = createBrowserClient({
      baseUrl: "http://dash.test/api",
      fetch: fetchImpl,
      csrfToken: () => "tok",
    });
    await api.GET("/auth/me");
    await api.POST("/auth/logout");
    expect(seen.map((s) => [s.method, s.url])).toEqual([
      ["GET", "http://dash.test/api/auth/me"],
      ["POST", "http://dash.test/api/auth/logout"],
    ]);
    expect(seen[0]?.headers.get(CSRF_HEADER)).toBeNull();
    expect(seen[1]?.headers.get(CSRF_HEADER)).toBe("tok");
    expect(seen.every((s) => s.credentials === "same-origin")).toBe(true);
  });

  it("skips the header when there is no token yet (before login)", async () => {
    const { seen, fetchImpl } = recorder();
    const api = createBrowserClient({ baseUrl: "http://dash.test/api", fetch: fetchImpl, csrfToken: () => undefined });
    await api.POST("/auth/login", { body: { username: "me", password: "x".repeat(12), code: "123456" } });
    expect(seen[0]?.headers.get(CSRF_HEADER)).toBeNull();
  });

  it("defaults to the same-origin /api path and the cookie jar", () => {
    expect(createBrowserClient()).toHaveProperty("POST");
  });
});

describe("createServerClient", () => {
  it("forwards the incoming Cookie header", async () => {
    const { seen, fetchImpl } = recorder();
    const api = createServerClient({ baseUrl: "http://api.test", cookie: "tradex_session=s1", fetch: fetchImpl });
    await api.GET("/portfolio");
    expect(seen[0]?.url).toBe("http://api.test/portfolio");
    expect(seen[0]?.headers.get("cookie")).toBe("tradex_session=s1");
  });

  it("sends no cookie header when there is none", async () => {
    const { seen, fetchImpl } = recorder();
    await createServerClient({ baseUrl: "http://api.test", fetch: fetchImpl }).GET("/portfolio");
    expect(seen[0]?.headers.get("cookie")).toBeNull();
  });
});

describe("errorDetail", () => {
  it("reads FastAPI error bodies", () => {
    expect(errorDetail({ detail: "locked" })).toBe("locked");
    expect(errorDetail({ detail: [{ msg: "too short" }, { msg: "bad" }] })).toBe("too short; bad");
    expect(errorDetail({ detail: [{}] })).toBe("invalid input");
    expect(errorDetail("nope")).toBe("unexpected error");
    expect(errorDetail(undefined)).toBe("unexpected error");
    expect(errorDetail({ detail: 5 })).toBe("unexpected error");
  });
});

function reply(status: number, body: unknown): Sent<{ id: string }> {
  const response = new Response(null, { status });
  return status < 300
    ? { data: body as { id: string }, error: undefined, response }
    : { data: undefined, error: body, response };
}

describe("withReauth", () => {
  it("sends one idempotency key and returns the data", async () => {
    const send = vi.fn(async (_h: CommandHeaders) => reply(202, { id: "c1" }));
    const out = await withReauth(send, { askCode: async () => null, newKey: () => "k1" });
    expect(out).toEqual({ ok: true, data: { id: "c1" } });
    expect(send).toHaveBeenCalledWith({ [IDEMPOTENCY_HEADER]: "k1" });
  });

  it("asks for a code when re-authentication is required and retries with the same key", async () => {
    const send = vi
      .fn<(h: CommandHeaders) => Promise<Sent<{ id: string }>>>()
      .mockResolvedValueOnce(reply(403, { detail: REAUTH_REQUIRED }))
      .mockResolvedValueOnce(reply(403, { detail: "re-authentication failed" }))
      .mockResolvedValueOnce(reply(202, { id: "c2" }));
    const askCode = vi.fn<(why: string | null) => Promise<string | null>>().mockResolvedValueOnce("111111").mockResolvedValueOnce("222222");
    const out = await withReauth(send, { askCode, newKey: () => "k2" });
    expect(out).toEqual({ ok: true, data: { id: "c2" } });
    expect(askCode.mock.calls).toEqual([[null], ["re-authentication failed"]]);
    expect(send.mock.calls.map((c) => c[0])).toEqual([
      { [IDEMPOTENCY_HEADER]: "k2" },
      { [IDEMPOTENCY_HEADER]: "k2", [REAUTH_HEADER]: "111111" },
      { [IDEMPOTENCY_HEADER]: "k2", [REAUTH_HEADER]: "222222" },
    ]);
  });

  it("stops when you cancel the code prompt", async () => {
    const send = vi.fn(async () => reply(403, { detail: REAUTH_REQUIRED }));
    const out = await withReauth(send, { askCode: async () => null, newKey: () => "k" });
    expect(out).toEqual({ ok: false, cancelled: true, status: 403, detail: REAUTH_REQUIRED });
  });

  it("gives up after three wrong codes", async () => {
    const send = vi.fn(async (h: CommandHeaders) =>
      reply(403, { detail: h[REAUTH_HEADER] ? "re-authentication failed" : REAUTH_REQUIRED }),
    );
    const out = await withReauth(send, { askCode: async () => "000000", newKey: () => "k" });
    expect(out).toEqual({ ok: false, cancelled: false, status: 403, detail: "re-authentication failed" });
    expect(send).toHaveBeenCalledTimes(4);
  });

  it("passes other errors through and uses a random key by default", async () => {
    const send = vi.fn(async (_h: CommandHeaders) => reply(409, { detail: "replayed with another kind" }));
    const out = await withReauth(send, { askCode: async () => "1" });
    expect(out).toEqual({ ok: false, cancelled: false, status: 409, detail: "replayed with another kind" });
    expect(send.mock.calls[0]?.[0][IDEMPOTENCY_HEADER]).toMatch(/^[0-9a-f-]{36}$/);
  });
});
