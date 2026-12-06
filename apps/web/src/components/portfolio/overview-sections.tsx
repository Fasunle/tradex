import { loadHistory, loadPortfolio } from "@/lib/server-api";

import { EquityPanel } from "./equity-panel";
import { GoalProgress } from "./goal-progress";
import { PortfolioCards } from "./portfolio-cards";
import { PositionsTable } from "./positions-table";

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="rounded-lg border border-zinc-800 bg-zinc-900/40 p-5">
      <h2 className="mb-4 text-sm font-medium text-zinc-300">{title}</h2>
      {children}
    </section>
  );
}

/** Async server component: headline numbers and open positions. */
export async function PortfolioSection({ load = loadPortfolio }: { load?: typeof loadPortfolio }) {
  const result = await load();
  if (!result.ok) {
    const waiting = result.status === 503;
    return (
      <p role="status" className="rounded-md border border-zinc-800 bg-zinc-900 px-4 py-3 text-sm text-zinc-300">
        {waiting
          ? "Waiting for the engine's first update. Start it with `pnpm engine`."
          : `Couldn't load the portfolio: ${result.detail}`}
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-6">
      <PortfolioCards portfolio={result.data} />
      <Card title="Open positions">
        <PositionsTable positions={result.data.positions} />
      </Card>
    </div>
  );
}

/** Async server component: equity vs benchmark, drawdown and goal progress. */
export async function HistorySection({ load = loadHistory }: { load?: typeof loadHistory }) {
  const result = await load("3m");
  if (!result.ok) {
    return <p className="text-sm text-red-400">Couldn&apos;t load the history: {result.detail}</p>;
  }
  return (
    <div className="grid gap-6 xl:grid-cols-3">
      <div className="xl:col-span-2">
        <Card title="Equity vs benchmark">
          <EquityPanel initial={result.data} />
        </Card>
      </div>
      <Card title="Goal progress">
        <GoalProgress progress={result.data.goal_progress} />
      </Card>
    </div>
  );
}
