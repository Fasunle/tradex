"use client";

import { type TradexClient, withReauth } from "@tradex/api-client";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { useAskCode } from "@/components/auth/reauth-provider";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { browserApi, waitForCommand, type WaitOptions } from "@/lib/commands";

type Phase = { kind: "idle" } | { kind: "busy"; label: string } | { kind: "done"; text: string; ok: boolean };

interface ProposalActionsProps {
  id: string;
  expired: boolean;
  api?: TradexClient;
  wait?: WaitOptions;
}

/**
 * Approve / reject. One idempotency key per click (a double click or a retry can't queue two
 * commands); the engine runs it within ~2 s and the outcome is shown here.
 */
export function ProposalActions({ id, expired, api, wait }: ProposalActionsProps) {
  const router = useRouter();
  const askCode = useAskCode();
  const [phase, setPhase] = useState<Phase>({ kind: "idle" });
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");

  async function run(action: "approve" | "reject") {
    const client = api ?? browserApi();
    setPhase({ kind: "busy", label: action === "approve" ? "Approving…" : "Rejecting…" });
    const out = await withReauth(
      (header) => {
        const params = { path: { proposal_id: id }, header };
        return action === "approve"
          ? client.POST("/proposals/{proposal_id}/approve", { params })
          : client.POST("/proposals/{proposal_id}/reject", { params, body: { reason } });
      },
      { askCode },
    );
    if (!out.ok) {
      setPhase({ kind: "done", ok: false, text: out.cancelled ? "Cancelled." : `Not sent: ${out.detail}` });
      return;
    }
    const settled = await waitForCommand(client, out.data.id, wait);
    const ok = settled.status === "done";
    const verb = action === "approve" ? "Approved" : "Rejected";
    setPhase({ kind: "done", ok, text: ok ? verb : `${settled.status}: ${settled.detail ?? "unknown"}` });
    router.refresh();
  }

  if (phase.kind === "done") {
    return (
      <p role="status" className={phase.ok ? "text-sm text-emerald-400" : "text-sm text-red-400"}>
        {phase.text}
      </p>
    );
  }
  const busy = phase.kind === "busy";
  if (expired) return <p className="text-sm text-zinc-500">Expired</p>;
  return (
    <div className="flex flex-wrap items-center gap-2">
      {busy ? <span className="text-sm text-zinc-400">{phase.label}</span> : null}
      {rejecting ? (
        <>
          <Input
            aria-label="Reason (optional)"
            placeholder="Reason (optional)"
            maxLength={200}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            className="h-8 w-56"
          />
          <Button size="sm" variant="destructive" disabled={busy} onClick={() => run("reject")}>
            Confirm reject
          </Button>
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => setRejecting(false)}>
            Back
          </Button>
        </>
      ) : (
        <>
          <Button size="sm" disabled={busy} onClick={() => run("approve")}>
            Approve
          </Button>
          <Button size="sm" variant="outline" disabled={busy} onClick={() => setRejecting(true)}>
            Reject
          </Button>
        </>
      )}
    </div>
  );
}
