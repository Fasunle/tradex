"use client";

import type { TradexClient } from "@tradex/api-client";
import { useState } from "react";

import { CommandStatus, useCommand } from "@/components/commands/use-command";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { WaitOptions } from "@/lib/commands";
import { isUsdAmount } from "@/lib/format";

/**
 * Move money between the vault and trading capital (spec 014). Raising trading capital asks for a
 * code (the API and the engine both check); locking money away never does. The engine refuses
 * more than the vault or trading capital holds.
 */
export function MoveMoney({ api, wait }: { api?: TradexClient; wait?: WaitOptions }) {
  const { phase, busy, run } = useCommand({ api, wait });
  const [amount, setAmount] = useState("");
  const [error, setError] = useState<string | null>(null);

  function send(to: "trading" | "vault") {
    if (!isUsdAmount(amount)) return setError("Enter an amount in USD.");
    setError(null);
    const body = { amount, memo: "" };
    void run(
      (c, header) =>
        to === "trading"
          ? c.POST("/capital/cap-raise", { params: { header }, body })
          : c.POST("/capital/lock", { params: { header }, body }),
      to === "trading"
        ? { busy: "Moving to trading…", done: "Moved. Bots can use it once you give them an allocation." }
        : { busy: "Moving to the vault…", done: "Moved to the vault. Bots can't use it." },
    );
  }

  return (
    <div className="flex max-w-lg flex-col gap-3">
      <div className="flex flex-col gap-2">
        <Label htmlFor="move-amount">Amount to move (USD)</Label>
        <Input id="move-amount" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button disabled={busy} onClick={() => send("trading")}>
          Move to trading
        </Button>
        <Button variant="outline" disabled={busy} onClick={() => send("vault")}>
          Move to vault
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
