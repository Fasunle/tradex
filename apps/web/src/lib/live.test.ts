import { describe, expect, it } from "vitest";

import { INITIAL, MAX_EVENTS, type LiveEvent, matches, nextDelay, reduce, socketUrl } from "./live";

const event = (id: string, kind = "order_filled", bot_id: string | null = "bot-a"): LiveEvent => ({
  id,
  kind,
  at: "2026-12-06T10:00:00+00:00",
  bot_id,
  payload: {},
});

describe("live reducer", () => {
  it("goes live on a snapshot and keeps events newest first, with the resume point", () => {
    let s = reduce(INITIAL, { type: "open" });
    expect(s.status).toBe("connecting");
    s = reduce(s, { type: "message", message: { type: "snapshot" } });
    expect(s.status).toBe("live");
    expect(s.snapshots).toBe(1);
    s = reduce(s, { type: "message", message: { type: "event", ...event("1-0") } });
    s = reduce(s, { type: "message", message: { type: "event", ...event("2-0") } });
    expect(s.events.map((e) => e.id)).toEqual(["2-0", "1-0"]);
    expect(s.lastId).toBe("2-0");
    expect(reduce(s, { type: "message", message: { type: "ping" } })).toBe(s);
  });

  it("drops a repeated event (sent twice around a snapshot) and caps the list", () => {
    let s = reduce(INITIAL, { type: "message", message: { type: "snapshot" } });
    s = reduce(s, { type: "message", message: { type: "event", ...event("1-0") } });
    expect(reduce(s, { type: "message", message: { type: "event", ...event("1-0") } }).events).toHaveLength(1);
    for (let i = 2; i < MAX_EVENTS + 10; i++) {
      s = reduce(s, { type: "message", message: { type: "event", ...event(`${i}-0`) } });
    }
    expect(s.events).toHaveLength(MAX_EVENTS);
  });

  it("reconnects after a drop, counts attempts, and a resync counts as a fresh snapshot", () => {
    let s = reduce(INITIAL, { type: "message", message: { type: "snapshot" } });
    s = reduce(s, { type: "closed", code: 1006 });
    expect(s).toMatchObject({ status: "reconnecting", attempt: 1 });
    s = reduce(s, { type: "closed", code: 1006 });
    expect(s.attempt).toBe(2);
    s = reduce(s, { type: "message", message: { type: "resync" } });
    expect(s).toMatchObject({ status: "live", attempt: 0, snapshots: 2 });
  });

  it("stops on an expired session or a refused origin", () => {
    expect(reduce(INITIAL, { type: "closed", code: 4401 }).status).toBe("signed_out");
    expect(reduce(INITIAL, { type: "closed", code: 4403 }).status).toBe("refused");
  });
});

describe("live helpers", () => {
  it("backs off exponentially up to 30 s", () => {
    expect([0, 1, 2, 3, 10].map(nextDelay)).toEqual([1000, 2000, 4000, 8000, 30_000]);
  });

  it("builds the same-origin socket URL, resuming after the last event", () => {
    expect(socketUrl({ protocol: "http:", host: "localhost:3000" }, null)).toBe("ws://localhost:3000/api/ws/events");
    expect(socketUrl({ protocol: "https:", host: "tradex.example" }, "5-1")).toBe(
      "wss://tradex.example/api/ws/events?last_id=5-1",
    );
  });

  it("matches events by kind and bot", () => {
    expect(matches(event("1-0"), {})).toBe(true);
    expect(matches(event("1-0"), { kinds: ["order_filled"], botId: "bot-a" })).toBe(true);
    expect(matches(event("1-0"), { kinds: ["bot_halted"] })).toBe(false);
    expect(matches(event("1-0"), { botId: "bot-b" })).toBe(false);
  });
});
