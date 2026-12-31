import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import { botLabel, formatMoney, formatQty } from "@/lib/format";
import type { Proposal } from "@/lib/server-api";

import { ProposalActions } from "./proposal-actions";

/** Minutes left before a pending proposal expires (0 when it has). */
export function minutesLeft(expiresAt: string, now: Date): number {
  return Math.max(0, Math.floor((Date.parse(expiresAt) - now.getTime()) / 60_000));
}

export function ProposalRow({ proposal: p, now }: { proposal: Proposal; now: Date }) {
  const pending = p.status === "pending";
  const left = minutesLeft(p.expires_at, now);
  return (
    <li className="flex flex-col gap-3 rounded-lg border border-zinc-800 bg-zinc-900/40 p-4 md:flex-row md:items-center md:justify-between">
      <div className="flex flex-col gap-1">
        <div className="flex flex-wrap items-center gap-2">
          <Link href={`/proposals/${encodeURIComponent(p.id)}`} className="font-medium underline-offset-4 hover:underline">
            Buy {formatQty(p.quantity)} {p.symbol}
          </Link>
          <Badge variant={pending ? "default" : "secondary"}>{p.status}</Badge>
          {p.research ? (
            <Badge variant="outline">
              {p.research.verdict} · {p.research.conviction}/5
            </Badge>
          ) : null}
        </div>
        <p className="text-sm text-zinc-400">
          {botLabel(p.bot_id)} · entry ~{formatMoney(p.entry_price)} · stop {formatMoney(p.stop)}
          {pending ? ` · expires in ${left} min` : p.decided_by ? ` · by ${p.decided_by}` : ""}
        </p>
        <p className="text-sm text-zinc-500">{p.detail}</p>
      </div>
      {pending ? <ProposalActions id={p.id} expired={left === 0} /> : null}
    </li>
  );
}

export function ProposalList({ proposals, now }: { proposals: readonly Proposal[]; now: Date }) {
  if (proposals.length === 0) {
    return <p className="text-sm text-zinc-400">No proposals yet. The bots propose trades here at L1 autonomy.</p>;
  }
  return (
    <ul className="flex flex-col gap-3">
      {proposals.map((p) => (
        <ProposalRow key={p.id} proposal={p} now={now} />
      ))}
    </ul>
  );
}
