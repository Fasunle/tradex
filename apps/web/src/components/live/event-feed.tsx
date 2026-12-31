"use client";

import { botLabel } from "@/lib/format";
import { type LiveEvent, matches } from "@/lib/live";

import { useLive } from "./live-provider";

const QUIET = new Set(["state_published"]); // every minute: refreshes pages, not worth a line

/** "order_filled" → "Order filled". */
export function humanize(kind: string): string {
  const words = kind.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

const SUMMARY_KEYS = ["symbol", "side", "quantity", "qty", "price", "stop", "reason", "detail", "status"] as const;

/** A short, text-only line from the payload's well-known fields. */
export function summarize(event: LiveEvent): string {
  return SUMMARY_KEYS.flatMap((key) => {
    const value = event.payload[key];
    return typeof value === "string" || typeof value === "number" ? [`${key} ${String(value)}`] : [];
  })
    .join(" · ")
    .slice(0, 160);
}

interface EventFeedProps {
  botId?: string;
  limit?: number;
}

/** Signals, risk decisions, orders, fills and exits as they happen (doc 02 §3.9). */
export function EventFeed({ botId, limit = 50 }: EventFeedProps) {
  const { events, status } = useLive();
  const shown = events.filter((e) => !QUIET.has(e.kind) && matches(e, botId ? { botId } : {})).slice(0, limit);
  return (
    <section aria-label="Live events" className="rounded-lg border border-zinc-800 p-4">
      <h2 className="mb-3 text-sm font-medium text-zinc-300">
        Live events <span className="text-xs text-zinc-500">({status === "live" ? "live" : status})</span>
      </h2>
      {shown.length === 0 ? (
        <p className="text-sm text-zinc-500">No events since this page opened.</p>
      ) : (
        <ol className="flex flex-col gap-2 text-sm">
          {shown.map((e) => (
            <li key={e.id} className="flex flex-wrap gap-x-3 gap-y-1">
              <time dateTime={e.at} className="text-zinc-500 tabular-nums">
                {e.at.slice(11, 19)}
              </time>
              <span className="font-medium">{humanize(e.kind)}</span>
              {e.bot_id && !botId ? <span className="text-zinc-400">{botLabel(e.bot_id)}</span> : null}
              <span className="text-zinc-400">{summarize(e)}</span>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
