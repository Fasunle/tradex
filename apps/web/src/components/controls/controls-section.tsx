import { LiveRefresh } from "@/components/live/live-provider";
import { loadPortfolio } from "@/lib/server-api";

import { ControlsPanel } from "./controls";

/** Async server component: breaker states from the engine's snapshot, plus the controls. */
export async function ControlsSection({ load = loadPortfolio }: { load?: typeof loadPortfolio }) {
  const result = await load();
  if (!result.ok) {
    const text = result.status === 503 ? "Waiting for the engine to publish its state." : `Couldn't load the breakers: ${result.detail}`;
    return <p className="text-sm text-zinc-400">{text}</p>;
  }
  return (
    <>
      <LiveRefresh />
      <ControlsPanel breakers={result.data.breakers} />
    </>
  );
}
