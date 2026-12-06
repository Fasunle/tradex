import { loadGoals } from "@/lib/server-api";

import { GoalWizard } from "./goal-wizard";

/** Async server component: your stored goals (or the defaults) into the wizard. */
export async function GoalsLoader({ load = loadGoals }: { load?: typeof loadGoals }) {
  const result = await load();
  if (!result.ok) return <p className="text-sm text-red-400">Couldn&apos;t load your goals: {result.detail}</p>;
  return <GoalWizard initial={result.data} />;
}
