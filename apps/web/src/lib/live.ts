/**
 * Live updates (spec 012): the browser's view of `WS /api/ws/events` as a pure reducer, so the
 * connection logic is testable without a socket. The snapshot is the truth; events are
 * notifications that tell pages to reload their data and feed the event list.
 */

export interface LiveEvent {
  id: string;
  kind: string;
  at: string;
  bot_id: string | null;
  payload: Record<string, unknown>;
}

export type LiveMessage =
  | { type: "snapshot" }
  | { type: "resync" }
  | ({ type: "event" } & LiveEvent)
  | { type: "ping" };

export type LiveStatus = "connecting" | "live" | "reconnecting" | "signed_out" | "refused";

export interface LiveState {
  status: LiveStatus;
  attempt: number; // reconnects since the last good snapshot (drives the backoff)
  lastId: string | null; // resume point: the newest event seen
  snapshots: number; // bumps on every snapshot/resync, so pages reload everything
  events: LiveEvent[]; // newest first
}

export type LiveAction = { type: "open" } | { type: "message"; message: LiveMessage } | { type: "closed"; code: number };

export const MAX_EVENTS = 200;
export const CLOSE_UNAUTHORIZED = 4401; // tradex_api.routers.ws
export const CLOSE_FORBIDDEN = 4403;

export const INITIAL: LiveState = { status: "connecting", attempt: 0, lastId: null, snapshots: 0, events: [] };

export function reduce(state: LiveState, action: LiveAction): LiveState {
  switch (action.type) {
    case "open":
      return { ...state, status: state.attempt === 0 ? "connecting" : "reconnecting" };
    case "closed":
      if (action.code === CLOSE_UNAUTHORIZED) return { ...state, status: "signed_out" };
      if (action.code === CLOSE_FORBIDDEN) return { ...state, status: "refused" };
      return { ...state, status: "reconnecting", attempt: state.attempt + 1 };
    case "message":
      return onMessage(state, action.message);
  }
}

function onMessage(state: LiveState, message: LiveMessage): LiveState {
  if (message.type === "ping") return state;
  if (message.type === "snapshot" || message.type === "resync") {
    return { ...state, status: "live", attempt: 0, snapshots: state.snapshots + 1 };
  }
  const event: LiveEvent = {
    id: message.id,
    kind: message.kind,
    at: message.at,
    bot_id: message.bot_id,
    payload: message.payload,
  };
  if (state.events.some((e) => e.id === event.id)) return state; // sent twice around a snapshot
  return { ...state, lastId: event.id, events: [event, ...state.events].slice(0, MAX_EVENTS) };
}

/** Reconnect delay: 1 s, 2 s, 4 s … up to 30 s. */
export function nextDelay(attempt: number): number {
  return Math.min(1000 * 2 ** attempt, 30_000);
}

/** Same origin as the page (the `/api` rewrite passes WebSocket upgrades to FastAPI). */
export function socketUrl(location: { protocol: string; host: string }, lastId: string | null): string {
  const scheme = location.protocol === "https:" ? "wss:" : "ws:";
  const resume = lastId ? `?last_id=${encodeURIComponent(lastId)}` : "";
  return `${scheme}//${location.host}/api/ws/events${resume}`;
}

export interface EventFilter {
  kinds?: readonly string[];
  botId?: string;
}

export function matches(event: LiveEvent, { kinds, botId }: EventFilter): boolean {
  return (kinds === undefined || kinds.includes(event.kind)) && (botId === undefined || event.bot_id === botId);
}
