"use client";

import { type CommandHeaders, type Sent, type TradexClient, withReauth } from "@tradex/api-client";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { useAskCode } from "@/components/auth/reauth-provider";
import { browserApi, type Command, waitForCommand, type WaitOptions } from "@/lib/commands";

export type Phase =
  | { kind: "idle" }
  | { kind: "busy"; label: string }
  | { kind: "done"; ok: boolean; text: string };

/** Sends one command with the given headers (idempotency key, and a fresh code on a retry). */
export type SendCommand = (client: TradexClient, headers: CommandHeaders) => Promise<Sent<Command>>;

export interface CommandOptions {
  api?: TradexClient | undefined;
  wait?: WaitOptions | undefined;
}

export interface Labels {
  busy: string;
  done: string;
}

/**
 * Runs dashboard commands the same way everywhere (spec 011/012): one idempotency key per click,
 * the re-auth dialog when the API asks for it (same key on the retry), then wait for the engine
 * and refresh the page's server data.
 */
export function useCommand({ api, wait }: CommandOptions = {}) {
  const router = useRouter();
  const askCode = useAskCode();
  const [phase, setPhase] = useState<Phase>({ kind: "idle" });

  async function run(send: SendCommand, labels: Labels): Promise<boolean> {
    const client = api ?? browserApi();
    setPhase({ kind: "busy", label: labels.busy });
    const out = await withReauth((headers) => send(client, headers), { askCode });
    if (!out.ok) {
      setPhase({ kind: "done", ok: false, text: out.cancelled ? "Cancelled." : `Not sent: ${out.detail}` });
      return false;
    }
    const settled = await waitForCommand(client, out.data.id, wait);
    const ok = settled.status === "done";
    setPhase({ kind: "done", ok, text: ok ? labels.done : `${settled.status}: ${settled.detail ?? "unknown"}` });
    router.refresh();
    return ok;
  }

  return { phase, busy: phase.kind === "busy", run, reset: () => setPhase({ kind: "idle" }) };
}

/** The outcome line under a command button. */
export function CommandStatus({ phase }: { phase: Phase }) {
  if (phase.kind === "idle") return null;
  if (phase.kind === "busy") return <span className="text-sm text-zinc-400">{phase.label}</span>;
  return (
    <p role="status" className={phase.ok ? "text-sm text-emerald-400" : "text-sm text-red-400"}>
      {phase.text}
    </p>
  );
}
