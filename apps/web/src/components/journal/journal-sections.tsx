import { Failed, Section } from "@/components/layout/section";
import { LiveRefresh } from "@/components/live/live-provider";
import { type JournalFilters, loadJournal } from "@/lib/server-api";

import { Comparison, JournalSummary, MissedList, TradeList } from "./journal";

type Search = Record<string, string | string[] | undefined>;

const BOT_ID = /^[A-Za-z0-9_.-]{1,80}$/; // the API's bot id pattern
const first = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v);

/** `?result=&bot=` from the URL; anything unexpected means "all". */
export function journalFilters(search: Search): JournalFilters {
  const result = first(search.result);
  const bot = first(search.bot);
  return {
    result: result === "won" || result === "lost" || result === "even" ? result : undefined,
    bot: bot && BOT_ID.test(bot) ? bot : undefined,
  };
}

/** Async server component: totals, trades, missed buys and what winners had in common. */
export async function JournalView({ filters, load = loadJournal }: { filters: JournalFilters; load?: typeof loadJournal }) {
  const result = await load(filters);
  if (!result.ok) return <Failed what="the journal" detail={result.detail} />;
  const j = result.data;
  return (
    <div className="flex flex-col gap-8">
      <LiveRefresh />
      <JournalSummary journal={j} filters={filters} />
      <Section title="Closed trades">
        <TradeList trades={j.trades} />
      </Section>
      <Section title="Winners against losers">
        <Comparison journal={j} />
      </Section>
      <Section title="Buys that never happened">
        <MissedList missed={j.missed} />
      </Section>
    </div>
  );
}

/** Async server component: the page's search params into `JournalView`. */
export async function JournalFromSearch({ searchParams }: { searchParams: Promise<Search> }) {
  return <JournalView filters={journalFilters(await searchParams)} />;
}
