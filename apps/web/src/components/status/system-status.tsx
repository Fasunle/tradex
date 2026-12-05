import type { SystemStatus } from "@/lib/api";

const LABELS: Record<SystemStatus["kind"], { text: string; tone: string }> = {
  ok: { text: "All systems operational", tone: "bg-emerald-500" },
  degraded: { text: "Degraded: some services are down", tone: "bg-amber-500" },
  unreachable: { text: "API unreachable", tone: "bg-red-500" },
};

/** Presentational card showing backend readiness. Data loading lives in `lib/api.ts`. */
export function SystemStatusCard({ status }: { status: SystemStatus }) {
  const label = LABELS[status.kind];
  return (
    <section aria-label="System status" className="rounded-lg border border-zinc-800 bg-zinc-900 p-5">
      <div className="flex items-center gap-2">
        <span aria-hidden="true" className={`h-2.5 w-2.5 rounded-full ${label.tone}`} />
        <h2 className="text-sm font-medium">{label.text}</h2>
      </div>
      {status.kind === "unreachable" ? (
        <p className="mt-3 text-sm text-zinc-400">{status.message}</p>
      ) : (
        <ul className="mt-3 grid grid-cols-2 gap-2 text-sm">
          {Object.entries(status.checks).map(([name, ok]) => (
            <li key={name} className="flex items-center justify-between rounded bg-zinc-950 px-3 py-2">
              <span className="capitalize text-zinc-300">{name}</span>
              <span className={ok ? "text-emerald-400" : "text-red-400"}>{ok ? "up" : "down"}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
