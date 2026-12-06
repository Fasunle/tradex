import { createServerClient } from "@tradex/api-client";
import { describe, expect, it } from "vitest";

import { browserApi, waitForCommand } from "./commands";

function sequence(...bodies: Array<Record<string, unknown> | null>) {
  let i = 0;
  return createServerClient({
    baseUrl: "http://api.test",
    fetch: async () => {
      const body = bodies[Math.min(i++, bodies.length - 1)];
      return body === null
        ? new Response(JSON.stringify({ detail: "x" }), { status: 404, headers: { "Content-Type": "application/json" } })
        : new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    },
  });
}

const base = { id: "c1", kind: "approve_proposal", actor: "me", reauthenticated: false, payload: {}, created_at: "", finished_at: null };
const noSleep = async () => {};

describe("waitForCommand", () => {
  it("polls until the engine finishes", async () => {
    const api = sequence({ ...base, status: "queued", result: null }, { ...base, status: "done", result: { status: "approved" } });
    await expect(waitForCommand(api, "c1", { sleep: noSleep })).resolves.toEqual({ status: "done", detail: null });
  });

  it("reports why a command failed or expired", async () => {
    const failed = sequence({ ...base, status: "failed", result: { error: "unknown proposal" } });
    await expect(waitForCommand(failed, "c1", { sleep: noSleep })).resolves.toEqual({
      status: "failed",
      detail: "unknown proposal",
    });
    const expired = sequence({ ...base, status: "expired", result: null });
    expect((await waitForCommand(expired, "c1", { sleep: noSleep })).detail).toMatch(/expired/);
  });

  it("stops waiting after the timeout", async () => {
    const api = sequence(null);
    const slept: number[] = [];
    const out = await waitForCommand(api, "c1", {
      intervalMs: 10,
      timeoutMs: 30,
      sleep: async (ms) => {
        slept.push(ms);
      },
    });
    expect(out.status).toBe("pending");
    expect(slept).toEqual([10, 10, 10, 10]);
  });

  it("waits with real timers by default", async () => {
    const api = sequence({ ...base, status: "queued", result: null }, { ...base, status: "done", result: null });
    await expect(waitForCommand(api, "c1", { intervalMs: 1 })).resolves.toEqual({ status: "done", detail: null });
  });
});

describe("browserApi", () => {
  it("is one shared client", () => {
    expect(browserApi()).toBe(browserApi());
  });
});
