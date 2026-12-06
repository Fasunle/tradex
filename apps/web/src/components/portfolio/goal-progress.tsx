import Link from "next/link";

import { formatMoney, formatPct } from "@/lib/format";
import type { History } from "@/lib/server-api";

type Progress = NonNullable<History["goal_progress"]>;

/** Where you are against the path to your target (all numbers from the API). */
export function GoalProgress({ progress }: { progress: Progress | null | undefined }) {
  if (!progress) {
    return (
      <p className="text-sm text-zinc-400">
        Set a target in <Link href="/settings/goals" className="underline underline-offset-4">your goals</Link> to
        track progress here.
      </p>
    );
  }
  const p = progress;
  return (
    <dl className="grid grid-cols-2 gap-x-6 gap-y-3 text-sm">
      <div>
        <dt className="text-zinc-500">Return so far (excl. deposits)</dt>
        <dd className="font-medium tabular-nums">{formatPct(p.actual_return_to_date, 2, { signed: true })}</dd>
      </div>
      <div>
        <dt className="text-zinc-500">Needed by now for your target</dt>
        <dd className="font-medium tabular-nums">{formatPct(p.required_return_to_date, 2, { signed: true })}</dd>
      </div>
      <div>
        <dt className="text-zinc-500">Status</dt>
        <dd className={p.on_track ? "font-medium text-emerald-400" : "font-medium text-amber-300"}>
          {p.on_track ? "On track" : "Behind target"}
        </dd>
      </div>
      <div>
        <dt className="text-zinc-500">Target value at the horizon</dt>
        <dd className="font-medium tabular-nums">{formatMoney(p.target_value)}</dd>
      </div>
      <div className="col-span-2">
        <dt className="text-zinc-500">Drawdown now vs your limit</dt>
        <dd className="font-medium tabular-nums">
          {formatPct(p.current_drawdown, 1)} of {formatPct(p.max_drawdown, 1)}
        </dd>
      </div>
    </dl>
  );
}
