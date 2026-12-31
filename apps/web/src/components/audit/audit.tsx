"use client";

import type { TradexClient } from "@tradex/api-client";
import { errorDetail } from "@tradex/api-client";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { browserApi } from "@/lib/commands";

type Check = { ok: true; text: string } | { ok: false; text: string };

/** Recompute the audit log's hash chain on the server and say whether anything was altered. */
export function VerifyChain({ api }: { api?: TradexClient }) {
  const [busy, setBusy] = useState(false);
  const [check, setCheck] = useState<Check | null>(null);

  async function verify() {
    setBusy(true);
    const { data, error } = await (api ?? browserApi()).GET("/audit/verify");
    setBusy(false);
    if (!data) return setCheck({ ok: false, text: `Couldn't verify: ${errorDetail(error)}` });
    setCheck(
      data.ok
        ? { ok: true, text: `Chain intact: ${data.entries} entries.` }
        : { ok: false, text: `Chain broken at entry #${data.broken_at ?? "?"}: the log was altered from there on.` },
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-3">
      <Button variant="outline" size="sm" disabled={busy} onClick={verify}>
        {busy ? "Verifying…" : "Verify chain"}
      </Button>
      {check ? (
        <p role="status" className={check.ok ? "text-sm text-emerald-400" : "text-sm text-red-400"}>
          {check.text}
        </p>
      ) : null}
    </div>
  );
}
