import { Failed, Section } from "@/components/layout/section";
import { LiveRefresh } from "@/components/live/live-provider";
import { loadCapital, loadHistory, loadPortfolio, loadSweeps, loadTransfers } from "@/lib/server-api";

import { CapitalCards, Exports, SweepHistory, TransfersTable } from "./capital";
import { MoveMoney } from "./move-money";
import { SimulatedTransfers } from "./simulated-transfers";

interface Loaders {
  capital?: typeof loadCapital;
  history?: typeof loadHistory;
  portfolio?: typeof loadPortfolio;
  sweeps?: typeof loadSweeps;
  transfers?: typeof loadTransfers;
}

/** Async server component: the whole Capital & payouts page. */
export async function CapitalSection({
  capital = loadCapital,
  history = loadHistory,
  portfolio = loadPortfolio,
  sweeps = loadSweeps,
  transfers = loadTransfers,
}: Loaders) {
  const [cap, hist, port, sw, tr] = await Promise.all([capital(), history("all"), portfolio(), sweeps(), transfers()]);
  // Simulated transfers only when the engine can simulate them: paper mode on the simulated
  // broker. On Alpaca paper (`pnpm engine`) the cash is Alpaca's, so explain how to change it.
  // Live or unknown mode: neither.
  const paper = port.ok && port.data.mode === "paper";
  const simulated = paper && port.data.simulated_transfers;
  return (
    <div className="flex flex-col gap-8">
      <LiveRefresh kinds={["external_transfer", "command_done", "state_published"]} />
      {cap.ok ? (
        <CapitalCards capital={cap.data} returnExDeposits={hist.ok ? hist.data.summary.return_ex_deposits : null} />
      ) : (
        <Failed what="capital" detail={cap.detail} />
      )}
      {cap.ok && cap.data.totals.length > 0 ? (
        <Section title="Move money">
          <p className="max-w-2xl text-sm text-zinc-400">
            Bots can only use trading capital. Money in the vault is out of their reach. Moving money to trading asks for a code.
          </p>
          <MoveMoney />
        </Section>
      ) : null}
      <div className="grid gap-8 xl:grid-cols-2">
        <Section title="Sweep history">{sw.ok ? <SweepHistory sweeps={sw.data} /> : <Failed what="sweeps" detail={sw.detail} />}</Section>
        <Section title="Deposits & withdrawals">
          {tr.ok ? <TransfersTable transfers={tr.data} /> : <Failed what="transfers" detail={tr.detail} />}
        </Section>
      </div>
      <Section title="Exports">
        <Exports />
      </Section>
      {simulated ? (
        <Section title="Simulated transfers (paper)">
          <SimulatedTransfers />
        </Section>
      ) : paper ? (
        <Section title="Deposits in paper mode">
          <p className="max-w-2xl text-sm text-zinc-400">
            The engine trades your Alpaca paper account, whose cash only Alpaca can change. To simulate a deposit or
            withdrawal, reset your Alpaca paper account to the new balance on Alpaca&apos;s dashboard. Reconciliation (every
            5 minutes) books the difference as a deposit to the vault or a withdrawal, exactly like a real transfer.
          </p>
        </Section>
      ) : null}
    </div>
  );
}
