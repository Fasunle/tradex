"use client";

import type { TradexClient } from "@tradex/api-client";
import Link from "next/link";

import { ConfirmCommand } from "@/components/commands/confirm-command";
import { CommandStatus, useCommand } from "@/components/commands/use-command";
import { Button } from "@/components/ui/button";
import type { WaitOptions } from "@/lib/commands";
import type { BotDetail } from "@/lib/server-api";

type Check = NonNullable<BotDetail["last_check"]>;
type TestTrade = NonNullable<BotDetail["test_trade"]>;

const DAY_MS = 86_400_000;
/** Newest daily price older than this: the strategy is looking at an old market. Stocks skip weekends. */
const STALE_DAYS: Record<string, number> = { crypto: 2, equity: 4 };
const STAGES: Record<TestTrade["stage"], { label: string; tone: string }> = {
  approval: { label: "Waiting for your approval", tone: "text-amber-300" },
  buying: { label: "Buying", tone: "text-sky-400" },
  protecting: { label: "Waiting for the stop loss", tone: "text-sky-400" },
  selling: { label: "Selling", tone: "text-sky-400" },
  done: { label: "Passed: buying, the stop loss and selling all work", tone: "text-emerald-400" },
  failed: { label: "Failed", tone: "text-red-400" },
  stuck: { label: "Couldn't sell. Press Test trade to try again", tone: "text-red-400" },
};

const time = (iso: string) => iso.slice(0, 16).replace("T", " ");

interface ActionProps {
  api?: TradexClient | undefined;
  wait?: WaitOptions | undefined;
}

function RunNow({ id, api, wait }: ActionProps & { id: string }) {
  const { phase, busy, run } = useCommand({ api, wait });
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button
        size="sm"
        variant="outline"
        disabled={busy}
        onClick={() =>
          run((c, header) => c.POST("/bots/{bot_id}/run", { params: { path: { bot_id: id }, header } }), {
            busy: "Checking the market…",
            done: "Checked.",
          })
        }
      >
        Run now
      </Button>
      <CommandStatus phase={phase} />
    </div>
  );
}

export function LastCheck({ check, market, now }: { check: Check; market: string; now: Date }) {
  const rows = Object.entries(check.checked);
  const age = check.prices_to ? (now.getTime() - Date.parse(check.prices_to)) / DAY_MS : null;
  const stale = age !== null && age > (STALE_DAYS[market] ?? 2) + 1; // a daily price is stamped at its day's start
  return (
    <div className="flex flex-col gap-2 text-sm">
      <p className="text-zinc-400">
        Last check {time(check.at)} UTC
        {check.prices_to ? `, with daily prices up to ${check.prices_to.slice(0, 10)}.` : "."}
      </p>
      {stale ? (
        <p className="text-amber-300">These prices are old. Run pnpm backfill, then press Run now again.</p>
      ) : null}
      {rows.length === 0 ? (
        <p className="text-amber-300">No price history for this bot yet. Run pnpm backfill first.</p>
      ) : (
        <ul className="flex flex-col gap-1">
          {rows.map(([symbol, text]) => (
            <li key={symbol}>
              <span className="font-medium">{symbol}</span> <span className="text-zinc-400">{text}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function TestTradeProgress({ test }: { test: TestTrade }) {
  const stage = STAGES[test.stage];
  return (
    <div className="flex flex-col gap-2 text-sm">
      <p className={stage.tone}>
        {stage.label}
        {test.stage === "approval" ? (
          <>
            {": "}
            <Link href={`/proposals/${encodeURIComponent(test.proposal_id)}`} className="underline underline-offset-4">
              open the proposal
            </Link>
          </>
        ) : null}
      </p>
      <ol className="flex flex-col gap-1">
        {test.steps.map((s) => (
          <li key={`${s.at} ${s.text}`} className="flex gap-3">
            <time dateTime={s.at} className="text-zinc-500 tabular-nums">
              {s.at.slice(11, 19)}
            </time>
            <span className={s.ok ? "text-zinc-300" : "text-red-400"}>{s.text}</span>
          </li>
        ))}
      </ol>
    </div>
  );
}

interface BotChecksProps extends ActionProps {
  bot: Pick<BotDetail, "id" | "asset_class" | "last_check" | "test_trade">;
  now: Date;
}

/** Two quick checks (spec 016): what the bot sees now, and whether its orders go through. */
export function BotChecks({ bot, now, api, wait }: BotChecksProps) {
  const stage = bot.test_trade?.stage;
  const running = stage !== undefined && !["done", "failed", "stuck"].includes(stage);
  return (
    <div className="grid gap-8 xl:grid-cols-2">
      <div className="flex flex-col gap-3">
        <p className="text-sm text-zinc-400">
          Checks the market now instead of waiting for the schedule, and says why the bot did or didn&apos;t trade.
        </p>
        <RunNow id={bot.id} api={api} wait={wait} />
        {bot.last_check ? <LastCheck check={bot.last_check} market={bot.asset_class} now={now} /> : null}
      </div>
      <div className="flex flex-col gap-3">
        <p className="text-sm text-zinc-400">
          Buys about $20 of a coin with paper money, checks the stop loss, then sells. It shows that orders work, not that the
          strategy makes money, and it stays out of this bot&apos;s results.
        </p>
        {bot.asset_class === "crypto" ? (
          <ConfirmCommand
            label="Test trade"
            title="Start a test trade?"
            description="Paper money only. Nothing is bought until you approve the proposal. After that it buys, waits for the stop loss and sells by itself, usually within a few minutes."
            confirmLabel="Start"
            labels={{ busy: "Starting…", done: "Started." }}
            send={(c, header) => c.POST("/bots/{bot_id}/test-trade", { params: { path: { bot_id: bot.id }, header } })}
            disabled={running}
            api={api}
            wait={wait}
          />
        ) : (
          <p className="text-sm text-zinc-500">Only for crypto bots for now: coins trade at any hour and in small amounts.</p>
        )}
        {bot.test_trade ? <TestTradeProgress test={bot.test_trade} /> : null}
      </div>
    </div>
  );
}
