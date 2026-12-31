"use client";

import type { TradexClient } from "@tradex/api-client";

import { ConfirmCommand } from "@/components/commands/confirm-command";
import type { WaitOptions } from "@/lib/commands";
import type { Portfolio } from "@/lib/server-api";

interface ControlProps {
  api?: TradexClient;
  wait?: WaitOptions;
}

/** Kill switch: always one confirm away, never needs a code (it only reduces risk). */
export function HaltButton({ api, wait }: ControlProps) {
  return (
    <ConfirmCommand
      label="Halt"
      variant="destructive"
      title="Halt all trading?"
      description="Stops all new entries, cancels working orders and exits every position. Re-arm from Controls."
      confirmLabel="Halt now"
      labels={{ busy: "Halting…", done: "Halted." }}
      reason={{ label: "Reason (optional)", required: false }}
      send={(client, header, reason) =>
        reason
          ? client.POST("/controls/halt", { params: { header }, body: { reason } })
          : client.POST("/controls/halt", { params: { header } })
      }
      api={api}
      wait={wait}
    />
  );
}

const BREAKERS: { key: keyof Portfolio["breakers"]; label: string; bad: boolean }[] = [
  { key: "killed", label: "Kill switch", bad: true },
  { key: "halted", label: "Halted", bad: true },
  { key: "reconciliation_halted", label: "Reconciliation halt", bad: true },
  { key: "entries_enabled", label: "New entries allowed", bad: false },
];

/** Breaker states plus halt, re-arm and reconciliation reset (re-arm and reset ask for a code). */
export function ControlsPanel({ breakers, api, wait }: ControlProps & { breakers: Portfolio["breakers"] }) {
  const tripped = breakers.killed || breakers.halted;
  return (
    <div className="flex max-w-2xl flex-col gap-6">
      <dl className="grid grid-cols-2 gap-2 rounded-lg border border-zinc-800 p-4 text-sm">
        {BREAKERS.map(({ key, label, bad }) => {
          const on = breakers[key];
          const alarm = on === bad;
          return (
            <div key={key} className="contents">
              <dt className="text-zinc-400">{label}</dt>
              <dd className={alarm ? "font-medium text-red-400" : "text-emerald-400"}>{on ? "Yes" : "No"}</dd>
            </div>
          );
        })}
      </dl>
      <section className="flex flex-col gap-3">
        <h2 className="text-sm font-medium text-zinc-300">Kill switch</h2>
        <HaltButton {...(api ? { api } : {})} {...(wait ? { wait } : {})} />
      </section>
      <section className="flex flex-col gap-3">
        <h2 className="text-sm font-medium text-zinc-300">Recovery</h2>
        <p className="text-sm text-zinc-400">
          Re-arm only after you know why it stopped. Both actions ask for a code and a written reason, and both are audited.
        </p>
        <ConfirmCommand
          label="Re-arm"
          disabled={!tripped}
          title="Re-arm trading?"
          description="New entries resume on the next cycle. The risk engine's limits still apply."
          confirmLabel="Re-arm"
          labels={{ busy: "Re-arming…", done: "Re-armed." }}
          reason={{ label: "Why is it safe to re-arm?", required: true }}
          send={(client, header, reason) => client.POST("/controls/rearm", { params: { header }, body: { reason } })}
          api={api}
          wait={wait}
        />
        <ConfirmCommand
          label="Reset reconciliation halt"
          disabled={!breakers.reconciliation_halted}
          title="Clear the reconciliation halt?"
          description="Only after checking positions and cash at the broker by hand."
          confirmLabel="Reset"
          labels={{ busy: "Resetting…", done: "Reset." }}
          reason={{ label: "What did you check?", required: true }}
          send={(client, header, reason) =>
            client.POST("/controls/reconciliation/reset", { params: { header }, body: { reason } })
          }
          api={api}
          wait={wait}
        />
      </section>
    </div>
  );
}
