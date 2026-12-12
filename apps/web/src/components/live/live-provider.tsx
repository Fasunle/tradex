"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { createContext, type ReactNode, useContext, useEffect, useReducer, useRef, useState } from "react";

import {
  CLOSE_FORBIDDEN,
  CLOSE_UNAUTHORIZED,
  type EventFilter,
  INITIAL,
  type LiveState,
  matches,
  nextDelay,
  reduce,
  socketUrl,
} from "@/lib/live";

/** The part of a WebSocket the provider uses (tests pass a fake). */
export interface SocketLike {
  onmessage: ((event: { data: unknown }) => void) | null;
  onclose: ((event: { code: number }) => void) | null;
  close(): void;
}

export type Connect = (url: string) => SocketLike;

const LiveContext = createContext<LiveState>(INITIAL);
// Module level, so it is the same function on every render (the effect depends on it).
const openSocket: Connect = (url) => {
  const ws = new WebSocket(url);
  const socket: SocketLike = { onmessage: null, onclose: null, close: () => ws.close() };
  ws.onmessage = (e) => socket.onmessage?.({ data: e.data });
  ws.onclose = (e) => socket.onclose?.({ code: e.code });
  return socket;
};

interface LiveProviderProps {
  children: ReactNode;
  connect?: Connect;
}

/**
 * One WebSocket per tab for every page in the shell: snapshot, then events; on a drop it
 * reconnects with backoff and resumes after the last event (or gets a resync). It stops when the
 * session has ended or the origin is refused.
 */
export function LiveProvider({ children, connect = openSocket }: LiveProviderProps) {
  const [state, dispatch] = useReducer(reduce, INITIAL);
  const [generation, setGeneration] = useState(0); // bump = reconnect
  const latest = useRef(state);
  useEffect(() => {
    latest.current = state; // read by the socket handlers below (declared first, so it runs first)
  });

  useEffect(() => {
    dispatch({ type: "open" });
    const socket = connect(socketUrl(window.location, latest.current.lastId));
    let alive = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    socket.onmessage = ({ data }) => {
      try {
        dispatch({ type: "message", message: JSON.parse(String(data)) });
      } catch {
        // not JSON: ignore it, the next snapshot or event carries the truth
      }
    };
    socket.onclose = ({ code }) => {
      if (!alive) return;
      const attempt = latest.current.attempt;
      dispatch({ type: "closed", code });
      if (code === CLOSE_UNAUTHORIZED || code === CLOSE_FORBIDDEN) return;
      timer = setTimeout(() => setGeneration((g) => g + 1), nextDelay(attempt));
    };
    return () => {
      alive = false;
      clearTimeout(timer);
      socket.close();
    };
  }, [generation, connect]);

  return <LiveContext.Provider value={state}>{children}</LiveContext.Provider>;
}

export function useLive(): LiveState {
  return useContext(LiveContext);
}

/** Says when live updates aren't flowing, so a page never looks live while it isn't. */
export function LiveBanner() {
  const { status } = useLive();
  if (status === "connecting" || status === "live") return null;
  const text = {
    reconnecting: "Reconnecting… live updates are paused, so this page may be out of date.",
    signed_out: "Your session has ended.",
    refused: "Live updates were refused (check TRADEX_API_ORIGIN matches this address).",
  }[status];
  return (
    <div role="status" className="mb-6 rounded-md border border-amber-500/40 bg-amber-500/10 px-4 py-2 text-sm text-amber-300">
      {text}{" "}
      {status === "signed_out" ? (
        <Link href="/login" className="underline">
          Sign in again
        </Link>
      ) : null}
    </div>
  );
}

/**
 * Reloads the page's server data (debounced) when a matching event arrives or after a resync.
 * Client state such as a half-filled form survives a refresh.
 */
export function LiveRefresh({ kinds, botId, delayMs = 1000 }: EventFilter & { delayMs?: number }) {
  const router = useRouter();
  const { snapshots, events } = useLive();
  const newest = events[0];
  const filter: EventFilter = { ...(kinds ? { kinds } : {}), ...(botId ? { botId } : {}) };
  const trigger = `${snapshots > 1 ? snapshots : 0}:${newest && matches(newest, filter) ? newest.id : ""}`;
  const handled = useRef(trigger); // the page was rendered from this state already
  useEffect(() => {
    if (trigger === handled.current) return;
    const timer = setTimeout(() => {
      handled.current = trigger;
      router.refresh();
    }, delayMs);
    return () => clearTimeout(timer);
  }, [trigger, delayMs, router]);
  return null;
}
