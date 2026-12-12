"use client";

import type { TradexClient } from "@tradex/api-client";
import { useState } from "react";

import { CommandStatus, useCommand } from "@/components/commands/use-command";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { WaitOptions } from "@/lib/commands";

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
  const { phase, busy, run } = useCommand({ api, wait });
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");

  function decide(action: "approve" | "reject") {
    return run(
      (client, header) => {
        const params = { path: { proposal_id: id }, header };
        return action === "approve"
          ? client.POST("/proposals/{proposal_id}/approve", { params })
          : client.POST("/proposals/{proposal_id}/reject", { params, body: { reason } });
      },
      action === "approve" ? { busy: "Approving…", done: "Approved" } : { busy: "Rejecting…", done: "Rejected" },
    );
  }

  if (phase.kind === "done") return <CommandStatus phase={phase} />;
  if (expired) return <p className="text-sm text-zinc-500">Expired</p>;
  return (
    <div className="flex flex-wrap items-center gap-2">
      <CommandStatus phase={phase} />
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
          <Button size="sm" variant="destructive" disabled={busy} onClick={() => decide("reject")}>
            Confirm reject
          </Button>
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => setRejecting(false)}>
            Back
          </Button>
        </>
      ) : (
        <>
          <Button size="sm" disabled={busy} onClick={() => decide("approve")}>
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
