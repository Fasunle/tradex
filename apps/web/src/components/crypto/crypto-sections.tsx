import Link from "next/link";

import { Failed, Section } from "@/components/layout/section";
import { LiveRefresh } from "@/components/live/live-provider";
import { PositionsTable } from "@/components/portfolio/positions-table";
import { formatQty } from "@/lib/format";
import { pairOf, symbolOf } from "@/lib/market";
import { loadCryptoSymbols, loadPortfolio, loadRecentFills } from "@/lib/server-api";

import { MarketScreen } from "./market-screen";

/** Async server component: the crypto instruments we track. */
export async function CryptoIndex({ load = loadCryptoSymbols }: { load?: typeof loadCryptoSymbols }) {
  const result = await load();
  if (!result.ok) return <Failed what="crypto instruments" detail={result.detail} />;
  if (result.data.length === 0) {
    return <p className="text-sm text-zinc-400">No crypto instruments yet. Run `pnpm backfill` to add the universe.</p>;
  }
  return (
    <ul className="flex flex-wrap gap-3">
      {result.data.map((s) => (
        <li key={s}>
          <Link href={`/crypto/${pairOf(s)}`} className="block rounded-md border border-zinc-800 px-4 py-2 font-medium hover:bg-zinc-900">
            {s}
          </Link>
        </li>
      ))}
    </ul>
  );
}

interface SymbolLoaders {
  portfolio?: typeof loadPortfolio;
  fills?: typeof loadRecentFills;
}

/** Async server component: our positions in the symbol (as of the engine's state) and the live screen. */
export async function CryptoSymbol({ pair, portfolio = loadPortfolio, fills = loadRecentFills }: { pair: string } & SymbolLoaders) {
  const symbol = symbolOf(pair);
  if (symbol === null) {
    return (
      <p className="text-sm text-zinc-400">
        Not a symbol.{" "}
        <Link href="/crypto" className="underline underline-offset-4">
          All crypto
        </Link>
      </p>
    );
  }
  const [p, f] = await Promise.all([portfolio(), fills()]);
  const held = p.ok ? p.data.positions.filter((x) => x.symbol === symbol) : [];
  const stops = held.flatMap((x) => (x.stop ? [{ price: x.stop, label: `${x.bot_id} stop (${formatQty(x.quantity)})` }] : []));
  return (
    <div className="flex flex-col gap-8">
      <LiveRefresh kinds={["state_published", "order_submitted"]} delayMs={3000} />
      <Section title={p.ok ? `Our positions (as of ${p.data.as_of.slice(11, 16)} UTC)` : "Our positions"}>
        {p.ok ? <PositionsTable positions={held} context={{ now: new Date() }} /> : <Failed what="positions" detail={p.detail} />}
      </Section>
      <MarketScreen pair={pair} symbol={symbol} fills={f.ok ? f.data : []} stops={stops} />
    </div>
  );
}

/** Async server component: the `[pair]` param into `CryptoSymbol`. */
export async function CryptoFromParams({ params }: { params: Promise<{ pair: string }> }) {
  const { pair } = await params;
  return <CryptoSymbol pair={decodeURIComponent(pair)} />;
}
