import Link from "next/link";

import { Failed, Section } from "@/components/layout/section";
import { Thesis } from "@/components/proposals/thesis";
import { loadReport, loadReports, loadScorecard } from "@/lib/server-api";

import { ReportsTable, ScorecardTable } from "./research";

interface Loaders {
  reports?: typeof loadReports;
  scorecard?: typeof loadScorecard;
}

/** Async server component: the watchlist of reports and the research scorecard. */
export async function ResearchOverview({ reports = loadReports, scorecard = loadScorecard }: Loaders) {
  const [list, card] = await Promise.all([reports(), scorecard()]);
  return (
    <div className="flex flex-col gap-8">
      <Section title="Reports">{list.ok ? <ReportsTable reports={list.data} /> : <Failed what="reports" detail={list.detail} />}</Section>
      <Section title="Scorecard">
        {card.ok ? <ScorecardTable scorecard={card.data} /> : <Failed what="the scorecard" detail={card.detail} />}
      </Section>
    </div>
  );
}

/** Async server component: one report with its sources (rendered as text, never HTML). */
export async function ReportDetail({ id, load = loadReport }: { id: string; load?: typeof loadReport }) {
  const result = await load(id);
  if (result.ok) return <Thesis report={result.data} />;
  if (result.status === 404 || result.status === 422) {
    return (
      <p className="text-sm text-zinc-400">
        Report not found.{" "}
        <Link href="/research" className="underline underline-offset-4">
          All research
        </Link>
      </p>
    );
  }
  return <Failed what="the report" detail={result.detail} />;
}

/** Async server component: the `[id]` param into `ReportDetail`. */
export async function ReportFromParams({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <ReportDetail id={decodeURIComponent(id)} />;
}
