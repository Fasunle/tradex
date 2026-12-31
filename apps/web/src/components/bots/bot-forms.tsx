"use client";

import type { TradexClient } from "@tradex/api-client";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { CommandStatus, useCommand } from "@/components/commands/use-command";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { WaitOptions } from "@/lib/commands";
import type { Bot } from "@/lib/server-api";

import { AUTONOMY, MARKETS } from "./bot-card";
import { DEFAULT_PERCENTS, LimitFields, type Limits, limitsProblem, toRatios } from "./loss-limits";

const NAME = /^[A-Za-z0-9_.-]{1,80}$/;
const MONEY = /^\d{1,12}(\.\d{1,2})?$/;
const RESERVED = new Set(["strategies", "new"]); // fixed paths under /bots

export interface NewBot {
  name: string;
  strategy: string;
  asset_class: "crypto" | "equity";
  allocation: string;
  max_positions: string;
}

/** What's wrong with the new bot, or null. The API and engine check everything again. */
export function newBotProblem(b: NewBot, strategies: readonly string[]): string | null {
  if (!NAME.test(b.name) || RESERVED.has(b.name.toLowerCase())) {
    return "Name: letters, digits, dot, dash or underscore (not a reserved word).";
  }
  if (!strategies.includes(b.strategy)) return "Pick a strategy.";
  if (!MONEY.test(b.allocation)) return "Allocation: an amount in USD (0 is allowed).";
  const max = Number(b.max_positions);
  if (!Number.isInteger(max) || max < 1 || max > 25) return "Max positions: 1 to 25.";
  return null;
}

interface FormProps {
  api?: TradexClient;
  wait?: WaitOptions;
}

/** Create a bot. It starts paused at L1; a non-zero allocation or a looser loss limit asks for a code. */
export function CreateBotForm({ strategies, api, wait }: FormProps & { strategies: readonly string[] }) {
  const router = useRouter();
  const { phase, busy, run } = useCommand({ api, wait });
  const [draft, setDraft] = useState<NewBot>({
    name: "",
    strategy: strategies[0] ?? "",
    asset_class: "crypto",
    allocation: "0",
    max_positions: "5",
  });
  const [limits, setLimits] = useState<Limits>(DEFAULT_PERCENTS);
  const [error, setError] = useState<string | null>(null);
  const set = <K extends keyof NewBot>(key: K, value: NewBot[K]) => setDraft((d) => ({ ...d, [key]: value }));

  if (strategies.length === 0) {
    return <p className="text-sm text-zinc-400">No strategies yet: start the engine (`pnpm engine`) so it can publish them.</p>;
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    const problem = newBotProblem(draft, strategies) ?? limitsProblem(limits);
    setError(problem);
    if (problem) return;
    const body = {
      name: draft.name,
      strategy: draft.strategy,
      asset_class: draft.asset_class,
      allocation: draft.allocation,
      max_positions: Number(draft.max_positions),
      limits: toRatios(limits),
    };
    const ok = await run((c, header) => c.POST("/bots", { params: { header }, body }), {
      busy: "Creating…",
      done: "Created: paused at L1. Resume it when you're ready.",
    });
    if (ok) router.push(`/bots/${encodeURIComponent(draft.name)}`);
  }

  return (
    <form onSubmit={submit} className="flex max-w-lg flex-col gap-4">
      <div className="flex flex-col gap-2">
        <Label htmlFor="bot-name">Name</Label>
        <Input id="bot-name" value={draft.name} onChange={(e) => set("name", e.target.value)} placeholder="crypto-trend" />
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="bot-strategy">Strategy</Label>
        <select
          id="bot-strategy"
          value={draft.strategy}
          onChange={(e) => set("strategy", e.target.value)}
          className="h-9 rounded-md border border-zinc-800 bg-transparent px-3 text-sm"
        >
          {strategies.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </select>
      </div>
      <fieldset className="flex gap-4 text-sm">
        <legend className="mb-2 text-sm font-medium">Market</legend>
        {(["crypto", "equity"] as const).map((m) => (
          <label key={m} className="flex items-center gap-2">
            <input type="radio" name="asset_class" checked={draft.asset_class === m} onChange={() => set("asset_class", m)} />
            {MARKETS[m]}
          </label>
        ))}
      </fieldset>
      <div className="flex flex-col gap-2">
        <Label htmlFor="bot-allocation">Allocation (USD)</Label>
        <Input id="bot-allocation" inputMode="decimal" value={draft.allocation} onChange={(e) => set("allocation", e.target.value)} />
        <p className="text-xs text-zinc-500">Its own capital cap. All allocations together can never exceed trading capital.</p>
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="bot-max">Max open positions</Label>
        <Input id="bot-max" inputMode="numeric" value={draft.max_positions} onChange={(e) => set("max_positions", e.target.value)} />
      </div>
      <LimitFields values={limits} onChange={setLimits} />
      {error ? (
        <p role="alert" className="text-sm text-red-400">
          {error}
        </p>
      ) : null}
      <div className="flex items-center gap-3">
        <Button type="submit" disabled={busy}>
          Create bot
        </Button>
        <CommandStatus phase={phase} />
      </div>
    </form>
  );
}

/** Change allocation, autonomy or params: one command each. Raising risk asks for a code. */
export function BotSettings({ bot, api, wait }: FormProps & { bot: Bot }) {
  const allocation = useCommand({ api, wait });
  const autonomy = useCommand({ api, wait });
  const params = useCommand({ api, wait });
  const [amount, setAmount] = useState(bot.allocation);
  const [level, setLevel] = useState(String(bot.autonomy));
  const [json, setJson] = useState(JSON.stringify(bot.params, null, 2));
  const [error, setError] = useState<string | null>(null);
  const path = { bot_id: bot.id };

  function saveAllocation() {
    if (!MONEY.test(amount)) return setError("Allocation: an amount in USD.");
    setError(null);
    void allocation.run((c, header) => c.PATCH("/bots/{bot_id}", { params: { path, header }, body: { allocation: amount } }), {
      busy: "Saving…",
      done: "Allocation saved.",
    });
  }

  function saveAutonomy() {
    setError(null);
    void autonomy.run(
      (c, header) => c.PATCH("/bots/{bot_id}", { params: { path, header }, body: { autonomy: Number(level) } }),
      { busy: "Saving…", done: "Autonomy saved." },
    );
  }

  function saveParams() {
    let parsed: unknown;
    try {
      parsed = JSON.parse(json);
    } catch {
      return setError("Params must be valid JSON.");
    }
    if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) return setError("Params must be a JSON object.");
    setError(null);
    void params.run(
      (c, header) =>
        c.PATCH("/bots/{bot_id}", { params: { path, header }, body: { params: parsed as Record<string, unknown> } }),
      { busy: "Saving…", done: "Params saved." },
    );
  }

  return (
    <div className="flex max-w-lg flex-col gap-6">
      <div className="flex flex-col gap-2">
        <Label htmlFor="edit-allocation">Allocation (USD)</Label>
        <div className="flex gap-2">
          <Input id="edit-allocation" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />
          <Button variant="outline" disabled={allocation.busy} onClick={saveAllocation}>
            Save
          </Button>
        </div>
        <CommandStatus phase={allocation.phase} />
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="edit-autonomy">Autonomy</Label>
        <div className="flex gap-2">
          <select
            id="edit-autonomy"
            value={level}
            onChange={(e) => setLevel(e.target.value)}
            className="h-9 flex-1 rounded-md border border-zinc-800 bg-transparent px-3 text-sm"
          >
            {AUTONOMY.map((label, i) => (
              <option key={label} value={i}>
                {label}
              </option>
            ))}
          </select>
          <Button variant="outline" disabled={autonomy.busy} onClick={saveAutonomy}>
            Save
          </Button>
        </div>
        <CommandStatus phase={autonomy.phase} />
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="edit-params">Strategy params (JSON)</Label>
        <textarea
          id="edit-params"
          rows={5}
          value={json}
          onChange={(e) => setJson(e.target.value)}
          className="rounded-md border border-zinc-800 bg-transparent p-2 font-mono text-xs"
        />
        <div>
          <Button variant="outline" disabled={params.busy} onClick={saveParams}>
            Save params
          </Button>
        </div>
        <CommandStatus phase={params.phase} />
      </div>
      {error ? (
        <p role="alert" className="text-sm text-red-400">
          {error}
        </p>
      ) : null}
    </div>
  );
}
