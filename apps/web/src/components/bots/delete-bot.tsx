"use client";

import type { TradexClient } from "@tradex/api-client";
import { useRouter } from "next/navigation";

import { ConfirmCommand } from "@/components/commands/confirm-command";
import type { WaitOptions } from "@/lib/commands";
import type { BotDetail, Proposal } from "@/lib/server-api";

const WORKING = new Set(["new", "submitted", "accepted", "partially_filled"]);

type DeletableBot = Pick<BotDetail, "id" | "status" | "crashed" | "open_positions" | "recent_orders">;

/** Why the bot can't be deleted yet, or null. The engine checks the same rules again (spec 013). */
export function deleteBlocker(bot: DeletableBot, proposals: readonly Pick<Proposal, "status">[]): string | null {
  if (bot.status === "running" && bot.crashed === null) return "Pause the bot first.";
  if (bot.open_positions > 0) return "Flatten the bot first: it holds a position.";
  if (bot.recent_orders.some((o) => WORKING.has(o.status))) return "Wait for its working orders, or flatten it.";
  if (proposals.some((p) => p.status === "pending")) return "Approve or reject its pending proposal first.";
  return null;
}

interface DeleteBotProps {
  bot: DeletableBot;
  proposals: readonly Pick<Proposal, "status">[];
  api?: TradexClient;
  wait?: WaitOptions;
}

/** Danger zone: delete a stopped, empty bot after typing its name. */
export function DeleteBot({ bot, proposals, api, wait }: DeleteBotProps) {
  const router = useRouter();
  const blocker = deleteBlocker(bot, proposals);
  return (
    <div className="flex flex-col gap-3 rounded-lg border border-red-900/60 p-4">
      <p className="text-sm text-zinc-400">
        Deleting removes the bot from the engine and frees its allocation. Its orders, trades and P&amp;L stay in your history
        under its name, so the name can&apos;t be used again. This can&apos;t be undone.
      </p>
      {blocker ? <p className="text-sm text-amber-400">{blocker}</p> : null}
      <ConfirmCommand
        label="Delete bot"
        variant="destructive"
        disabled={blocker !== null}
        title={`Delete ${bot.id}?`}
        description="The engine refuses if the bot is running, holds a position, has a working order or a pending proposal."
        confirmLabel="Delete"
        mustType={bot.id}
        labels={{ busy: "Deleting…", done: "Deleted." }}
        send={(c, header) => c.DELETE("/bots/{bot_id}", { params: { path: { bot_id: bot.id }, header } })}
        onDone={() => router.push("/bots")}
        api={api}
        wait={wait}
      />
    </div>
  );
}
