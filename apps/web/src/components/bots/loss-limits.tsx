"use client";

import type { TradexClient } from "@tradex/api-client";
import { useState } from "react";

import { CommandStatus, useCommand } from "@/components/commands/use-command";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { WaitOptions } from "@/lib/commands";
import { formatMoney, formatShare, percentToRatio, ratioToPercent } from "@/lib/format";
import type { Bot } from "@/lib/server-api";

export type Limits = Bot["limits"];
type LimitName = keyof Limits;

/** Ceilings are the hard caps in `tradex_risk.limits`; the API and engine check them again. */
const FIELDS: readonly { name: LimitName; label: string; max: number; hint: string }[] = [
  { name: "stop_loss", label: "Stop-loss per trade (%)", max: 10, hint: "Sells a position when its price falls this far below the entry." },
  { name: "risk_per_trade", label: "Risk per trade (% of allocation)", max: 2, hint: "Lost if the stop is hit. A wider stop means a smaller position." },
  { name: "daily_loss", label: "Daily loss (% of allocation)", max: 5, hint: "Closes this bot's positions until the next day (UTC)." },
  { name: "max_loss", label: "Maximum loss from its peak (% of allocation)", max: 30, hint: "Closes its positions and halts it until you resume it with a reason." },
];

/** The defaults of a new bot, as typed in the form (percent). */
export const DEFAULT_PERCENTS: Limits = { stop_loss: "1", risk_per_trade: "0.5", daily_loss: "2", max_loss: "10" };

const each = (f: (name: LimitName) => string): Limits => ({
  stop_loss: f("stop_loss"),
  risk_per_trade: f("risk_per_trade"),
  daily_loss: f("daily_loss"),
  max_loss: f("max_loss"),
});

export const toPercents = (limits: Limits): Limits => each((name) => ratioToPercent(limits[name]));

/** What the API stores ("1" → "0.01"). Call only when `limitsProblem` is null. */
export const toRatios = (percents: Limits): Limits => each((name) => percentToRatio(percents[name]) ?? "");

/** What's wrong with the typed percentages, or null. */
export function limitsProblem(percents: Limits): string | null {
  for (const { name, label, max } of FIELDS) {
    const value = percentToRatio(percents[name]) === null ? NaN : Number(percents[name]);
    if (!(value > 0 && value <= max)) return `${label}: above 0 and at most ${max}.`;
  }
  return null;
}

/** The four percentage inputs, shared by the create form and the bot page. */
export function LimitFields({ values, onChange }: { values: Limits; onChange: (values: Limits) => void }) {
  return (
    <fieldset className="grid gap-4 sm:grid-cols-2">
      <legend className="mb-2 text-sm font-medium">Loss limits</legend>
      {FIELDS.map(({ name, label, max, hint }) => (
        <div key={name} className="flex flex-col gap-2">
          <Label htmlFor={`limit-${name}`}>{label}</Label>
          <Input
            id={`limit-${name}`}
            inputMode="decimal"
            value={values[name]}
            onChange={(e) => onChange({ ...values, [name]: e.target.value })}
          />
          <p className="text-xs text-zinc-500">
            {hint} At most {max}%.
          </p>
        </div>
      ))}
    </fieldset>
  );
}

/** Change a bot's limits. Tightening is instant; loosening any of them asks for a code. */
export function LossLimitsForm({ bot, api, wait }: { bot: Pick<Bot, "id" | "limits">; api?: TradexClient; wait?: WaitOptions }) {
  const { phase, busy, run } = useCommand({ api, wait });
  const [values, setValues] = useState(() => toPercents(bot.limits));
  const [error, setError] = useState<string | null>(null);

  function save() {
    const problem = limitsProblem(values);
    setError(problem);
    if (problem) return;
    const params = { path: { bot_id: bot.id } };
    void run((c, header) => c.PATCH("/bots/{bot_id}", { params: { ...params, header }, body: { limits: toRatios(values) } }), {
      busy: "Saving…",
      done: "Loss limits saved.",
    });
  }

  return (
    <div className="flex max-w-2xl flex-col gap-3">
      <LimitFields values={values} onChange={setValues} />
      <p className="text-xs text-zinc-500">
        A new stop-loss applies to new trades. If the price jumps past a stop, the loss can be bigger than planned.
      </p>
      <div className="flex items-center gap-2">
        <Button variant="outline" disabled={busy} onClick={save}>
          Save limits
        </Button>
        <CommandStatus phase={phase} />
      </div>
      {error ? (
        <p role="alert" className="text-sm text-red-400">
          {error}
        </p>
      ) : null}
    </div>
  );
}

/** What the bot has lost against its two loss limits, as of the engine's last check. */
export function LossStatus({ losses }: { losses: Bot["losses"] }) {
  if (!losses) return <p className="text-sm text-zinc-400">Not checked yet: the engine does it every minute while it runs.</p>;
  const rows = [
    ["Lost today", losses.today, losses.today_limit],
    ["Lost from its peak", losses.from_peak, losses.from_peak_limit],
  ] as const;
  return (
    <dl className="grid max-w-2xl grid-cols-2 gap-3 text-sm">
      {rows.map(([label, lost, limit]) => (
        <div key={label} className="flex flex-col">
          <dt className="text-xs text-zinc-500">{label}</dt>
          <dd className="tabular-nums">
            {formatMoney(lost)} of {formatMoney(limit)} ({formatShare(lost, limit)})
          </dd>
        </div>
      ))}
    </dl>
  );
}
