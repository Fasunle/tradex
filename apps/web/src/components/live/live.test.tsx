import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { EventFeed, humanize, summarize } from "./event-feed";
import { type Connect, LiveBanner, LiveProvider, LiveRefresh, type SocketLike } from "./live-provider";

const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

class FakeSocket implements SocketLike {
  onmessage: SocketLike["onmessage"] = null;
  onclose: SocketLike["onclose"] = null;
  closed = false;
  constructor(readonly url: string) {}
  close() {
    this.closed = true;
  }
  send(message: object) {
    act(() => this.onmessage?.({ data: JSON.stringify(message) }));
  }
  drop(code = 1006) {
    act(() => this.onclose?.({ code }));
  }
}

function harness() {
  const sockets: FakeSocket[] = [];
  const connect: Connect = (url) => {
    const s = new FakeSocket(url);
    sockets.push(s);
    return s;
  };
  return { sockets, connect };
}

const fill = (id: string, bot_id = "bot-a") => ({
  type: "event",
  id,
  kind: "order_filled",
  at: "2026-12-06T10:11:12+00:00",
  bot_id,
  payload: { symbol: "BTC/USD", side: "buy", quantity: "0.01", nested: { x: 1 } },
});

beforeEach(() => {
  vi.useFakeTimers();
  refresh.mockClear();
});
afterEach(() => {
  vi.useRealTimers();
});

describe("LiveProvider", () => {
  it("connects same-origin, shows events, and resumes after the last one on a drop", () => {
    const { sockets, connect } = harness();
    render(
      <LiveProvider connect={connect}>
        <LiveBanner />
        <EventFeed />
      </LiveProvider>,
    );
    expect(sockets[0]?.url).toBe("ws://localhost:3000/api/ws/events");
    sockets[0]!.send({ type: "snapshot" });
    sockets[0]!.send(fill("7-0"));
    sockets[0]!.send({ type: "event", id: "8-0", kind: "state_published", at: "x", bot_id: null, payload: {} });
    expect(screen.getByText("Order filled")).toBeInTheDocument();
    expect(screen.getByText(/symbol BTC\/USD · side buy · quantity 0.01/)).toBeInTheDocument();
    expect(screen.queryByText("State published")).toBeNull(); // quiet kind
    sockets[0]!.drop();
    expect(screen.getByRole("status")).toHaveTextContent(/Reconnecting/);
    act(() => vi.advanceTimersByTime(1000));
    expect(sockets[1]?.url).toBe("ws://localhost:3000/api/ws/events?last_id=8-0");
    sockets[1]!.send({ type: "resync" });
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("stops and says so when the session ends, and ignores junk", () => {
    const { sockets, connect } = harness();
    const { unmount } = render(
      <LiveProvider connect={connect}>
        <LiveBanner />
      </LiveProvider>,
    );
    act(() => sockets[0]!.onmessage?.({ data: "not json" }));
    sockets[0]!.drop(4401);
    expect(screen.getByRole("link", { name: "Sign in again" })).toHaveAttribute("href", "/login");
    act(() => vi.advanceTimersByTime(60_000));
    expect(sockets).toHaveLength(1);
    unmount();
    expect(sockets[0]!.closed).toBe(true);
  });

  it("explains a refused origin", () => {
    const { sockets, connect } = harness();
    render(
      <LiveProvider connect={connect}>
        <LiveBanner />
      </LiveProvider>,
    );
    sockets[0]!.drop(4403);
    expect(screen.getByRole("status")).toHaveTextContent(/TRADEX_API_ORIGIN/);
  });
});

describe("the real socket adapter", () => {
  it("forwards a WebSocket's messages and closes to the provider", () => {
    const sockets = (WebSocket as unknown as { instances: { onmessage?: (e: { data: string }) => void; onclose?: (e: { code: number }) => void }[] }).instances;
    render(
      <LiveProvider>
        <LiveBanner />
        <EventFeed />
      </LiveProvider>,
    );
    const ws = sockets.at(-1)!;
    act(() => ws.onmessage?.({ data: JSON.stringify({ type: "snapshot" }) }));
    act(() => ws.onmessage?.({ data: JSON.stringify(fill("1-0")) }));
    expect(screen.getByText("Order filled")).toBeInTheDocument();
    act(() => ws.onclose?.({ code: 1006 }));
    expect(screen.getByRole("status")).toHaveTextContent(/Reconnecting/);
  });
});

describe("LiveRefresh", () => {
  it("reloads server data on a matching event or a resync, not on the first snapshot", () => {
    const { sockets, connect } = harness();
    render(
      <LiveProvider connect={connect}>
        <LiveRefresh botId="bot-a" />
      </LiveProvider>,
    );
    sockets[0]!.send({ type: "snapshot" });
    act(() => vi.advanceTimersByTime(2000));
    expect(refresh).not.toHaveBeenCalled();
    sockets[0]!.send(fill("1-0", "bot-b"));
    act(() => vi.advanceTimersByTime(2000));
    expect(refresh).not.toHaveBeenCalled();
    sockets[0]!.send(fill("2-0"));
    act(() => vi.advanceTimersByTime(2000));
    expect(refresh).toHaveBeenCalledTimes(1);
    sockets[0]!.drop();
    act(() => vi.advanceTimersByTime(1000));
    sockets[1]!.send({ type: "resync" });
    act(() => vi.advanceTimersByTime(2000));
    expect(refresh).toHaveBeenCalledTimes(2);
  });
});

describe("EventFeed", () => {
  it("filters to one bot and says when there's nothing yet", () => {
    const { sockets, connect } = harness();
    render(
      <LiveProvider connect={connect}>
        <EventFeed botId="bot-b" />
      </LiveProvider>,
    );
    expect(screen.getByText(/No events since this page opened/)).toBeInTheDocument();
    sockets[0]!.send({ type: "snapshot" });
    sockets[0]!.send(fill("1-0", "bot-a"));
    expect(screen.queryByText("Order filled")).toBeNull();
    sockets[0]!.send(fill("2-0", "bot-b"));
    expect(screen.getByText("Order filled")).toBeInTheDocument();
    expect(screen.getByText(/\(live\)/)).toBeInTheDocument();
  });

  it("humanizes kinds and keeps summaries short and text-only", () => {
    expect(humanize("risk_decision")).toBe("Risk decision");
    const long = { id: "1", kind: "x", at: "", bot_id: null, payload: { reason: "r".repeat(500), price: 5 } };
    expect(summarize(long)).toHaveLength(160);
    expect(summarize({ ...long, payload: { other: "y" } })).toBe("");
  });
});
