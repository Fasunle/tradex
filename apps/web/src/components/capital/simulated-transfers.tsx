"use client";

import type { TradexClient } from "@tradex/api-client";
import { useState } from "react";

import { CommandStatus, useCommand } from "@/components/commands/use-command";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { WaitOptions } from "@/lib/commands";

const MONEY = /^\d{1,12}(\.\d{1,2})?$/;

/**
 * Paper mode only: add or take out simulated cash, booked like a real transfer (deposits go to
 * the vault). The API refuses these in live mode; the page doesn't render this there.
 */
export function SimulatedTransfers({ api, wait }: { api?: TradexClient; wait?: WaitOptions }) {
  const { phase, busy, run } = useCommand({ api, wait });
  const [amount, setAmount] = useState("");
  const [memo, setMemo] = useState("");
  const [error, setError] = useState<string | null>(null);

  function send(direction: "deposit" | "withdrawal") {
    if (!MONEY.test(amount) || Number(amount) <= 0) return setError("Enter an amount in USD.");
    setError(null);
    const body = { amount, memo };
    void run(
      (c, header) =>
        direction === "deposit"
          ? c.POST("/capital/simulated-deposit", { params: { header }, body })
          : c.POST("/capital/simulated-withdrawal", { params: { header }, body }),
      direction === "deposit"
        ? { busy: "Depositing…", done: "Deposited (in the vault until you approve it for trading)." }
        : { busy: "Withdrawing…", done: "Withdrawn." },
    );
  }

  return (
    <div className="flex max-w-lg flex-col gap-3">
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="flex flex-col gap-2">
          <Label htmlFor="sim-amount">Amount (USD)</Label>
          <Input id="sim-amount" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="sim-memo">Memo (optional)</Label>
          <Input id="sim-memo" maxLength={200} value={memo} onChange={(e) => setMemo(e.target.value)} />
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="outline" disabled={busy} onClick={() => send("deposit")}>
          Simulate deposit
        </Button>
        <Button variant="outline" disabled={busy} onClick={() => send("withdrawal")}>
          Simulate withdrawal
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
