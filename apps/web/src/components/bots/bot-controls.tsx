"use client";

import type { TradexClient } from "@tradex/api-client";

import { ConfirmCommand } from "@/components/commands/confirm-command";
import { CommandStatus, useCommand } from "@/components/commands/use-command";
import { Button } from "@/components/ui/button";
import type { WaitOptions } from "@/lib/commands";
import type { Bot } from "@/lib/server-api";

interface BotControlsProps {
  bot: Pick<Bot, "id" | "status" | "crashed">;
  api?: TradexClient;
  wait?: WaitOptions;
}

/** Pause / resume this bot only, and flatten it (one confirm). None of these needs a code. */
export function BotControls({ bot, api, wait }: BotControlsProps) {
  const { phase, busy, run } = useCommand({ api, wait });
  const path = { bot_id: bot.id };
  const stopped = bot.status !== "running" || bot.crashed !== null;

  return (
    <div className="flex flex-wrap items-center gap-2">
      {stopped ? (
        <Button
          size="sm"
          disabled={busy}
          onClick={() =>
            run((c, header) => c.POST("/bots/{bot_id}/resume", { params: { path, header } }), {
              busy: "Resuming…",
              done: "Resumed.",
            })
          }
        >
          Resume
        </Button>
      ) : (
        <Button
          size="sm"
          variant="outline"
          disabled={busy}
          onClick={() =>
            run((c, header) => c.POST("/bots/{bot_id}/pause", { params: { path, header } }), {
              busy: "Pausing…",
              done: "Paused.",
            })
          }
        >
          Pause
        </Button>
      )}
      <ConfirmCommand
        label="Flatten"
        variant="destructive"
        title={`Flatten ${bot.id}?`}
        description="Pauses this bot, cancels its working orders and exits its positions at market-banded prices. Other bots keep running."
        confirmLabel="Flatten"
        labels={{ busy: "Flattening…", done: "Flattened." }}
        send={(c, header) => c.POST("/bots/{bot_id}/flatten", { params: { path, header } })}
        api={api}
        wait={wait}
      />
      <CommandStatus phase={phase} />
    </div>
  );
}
