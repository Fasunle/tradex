import Link from "next/link";

import { signOf } from "@/lib/format";
import { loadCapital } from "@/lib/server-api";

/** Async server component: says so when bots have no money to trade with (spec 014). */
export async function FundingNotice({ load = loadCapital }: { load?: typeof loadCapital }) {
  const result = await load();
  if (!result.ok) return null; // the page's own sections report API problems
  const total = result.data.totals[0];
  if (total && signOf(total.trading_capital) > 0) return null;
  return (
    <p role="status" className="mb-6 rounded-md border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-sm text-amber-200">
      {total ? (
        <>
          Trading capital is $0, so bots can&apos;t trade yet.{" "}
          <Link href="/capital" className="underline underline-offset-4">
            Move money from the vault
          </Link>
          .
        </>
      ) : (
        "No money recorded yet, so bots can't trade. Start the engine with `pnpm engine`: it books your broker balance the first time."
      )}
    </p>
  );
}
