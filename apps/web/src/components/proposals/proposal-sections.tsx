import Link from "next/link";
import { connection } from "next/server";

import { loadProposals, loadReport } from "@/lib/server-api";

import { ProposalList, ProposalRow } from "./proposal-list";
import { Thesis } from "./thesis";

/** Async server component: the inbox, pending first. */
export async function ProposalInbox({ load = loadProposals }: { load?: typeof loadProposals }) {
  await connection(); // the clock below must be read per request, never at build time
  const result = await load();
  if (!result.ok) return <p className="text-sm text-red-400">Couldn&apos;t load proposals: {result.detail}</p>;
  return <ProposalList proposals={result.data} now={new Date()} />;
}

interface DetailProps {
  id: string;
  loadAll?: typeof loadProposals;
  loadOne?: typeof loadReport;
}

/** Async server component: one proposal with the full research thesis behind it. */
export async function ProposalDetail({ id, loadAll = loadProposals, loadOne = loadReport }: DetailProps) {
  await connection();
  const all = await loadAll();
  if (!all.ok) return <p className="text-sm text-red-400">Couldn&apos;t load proposals: {all.detail}</p>;
  const proposal = all.data.find((p) => p.id === id);
  if (!proposal) {
    return (
      <p className="text-sm text-zinc-400">
        Proposal not found. <Link href="/proposals" className="underline underline-offset-4">Back to the inbox</Link>
      </p>
    );
  }
  const now = new Date();
  const report = proposal.research ? await loadOne(proposal.research.report_id) : null;
  return (
    <div className="flex flex-col gap-6">
      <ul>
        <ProposalRow proposal={proposal} now={now} />
      </ul>
      {report === null ? (
        <p className="text-sm text-zinc-400">No research report was found for this proposal.</p>
      ) : report.ok ? (
        <Thesis report={report.data} />
      ) : (
        <p className="text-sm text-red-400">Couldn&apos;t load the research report: {report.detail}</p>
      )}
    </div>
  );
}

/** Async server component: the detail page's `[id]` param into `ProposalDetail`. */
export async function ProposalFromParams({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <ProposalDetail id={decodeURIComponent(id)} />;
}
