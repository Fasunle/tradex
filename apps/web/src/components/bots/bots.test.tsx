import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { REAUTH_REQUIRED } from "@tradex/api-client";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ReauthProvider } from "@/components/auth/reauth-provider";
import { fakeApi } from "@/test/fake-api";
import { analytics, bot, botDetail, botHealth, botScore, fill, health, order, proposal, scores } from "@/test/fixtures";

import { PositionsTable } from "@/components/portfolio/positions-table";

import { BotCard, statusOf } from "./bot-card";
import { BotControls } from "./bot-controls";
import { BotSettings, CreateBotForm, newBotProblem, type NewBot } from "./bot-forms";
import { BotDetail, BotFromParams, BotsOverview, NewBot as NewBotSection } from "./bot-sections";
import { BotStats, DecisionsList, FillsTable, OrdersTable } from "./bot-tables";
import { DeleteBot, deleteBlocker } from "./delete-bot";

const router = { replace: vi.fn(), refresh: vi.fn(), push: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("next/server", () => ({ connection: async () => {} }));

beforeEach(() => {
  router.refresh.mockClear();
  router.push.mockClear();
});

const RATIOS = { stop_loss: "0.01", risk_per_trade: "0.005", daily_loss: "0.02", max_loss: "0.1" };

const command = (status: string, result: unknown = null) => ({
  status: 200,
  body: { id: "c1", kind: "x", status, actor: "me", reauthenticated: false, payload: {}, result, created_at: "", finished_at: null },
});
const queued = { status: 202, body: command("queued").body };
const noWait = { sleep: async () => {} };
const ok = <T,>(data: T) => async () => ({ ok: true as const, data });
const fail = (status: number, detail = "down") => async () => ({ ok: false as const, status, detail });

function shell(ui: ReactNode) {
  return render(<ReauthProvider>{ui}</ReauthProvider>);
}

describe("statusOf", () => {
  it.each([
    [{ status: "running", crashed: null }, "Running"],
    [{ status: "paused", crashed: null }, "Paused"],
    [{ status: "halted", crashed: null }, "Halted"],
    [{ status: "running", crashed: "boom" }, "Crashed"],
  ])("%o → %s", (b, label) => {
    expect(statusOf({ ...b, losses: null }).label).toBe(label);
  });
});

describe("BotCard", () => {
  it("shows status, money and a link to the bot", () => {
    shell(<BotCard bot={bot()} />);
    const card = screen.getByRole("article", { name: "crypto-trend" });
    expect(within(card).getByRole("link", { name: "crypto-trend" })).toHaveAttribute("href", "/bots/crypto-trend");
    expect(within(card).getByText("Running")).toBeInTheDocument();
    expect(within(card).getByText("$1,000.00 of $2,000.00 (50.0%)")).toBeInTheDocument();
    expect(within(card).getByText("+$100.00")).toHaveClass("text-emerald-400");
    expect(within(card).getByText("-$25.50")).toHaveClass("text-red-400");
    expect(within(card).getByText(/trend_rotation · Crypto · L1 propose & approve/)).toBeInTheDocument();
  });

  it("shows a crash and unknown values", () => {
    shell(<BotCard bot={bot({ crashed: "feed died", unrealized_pnl: null, asset_class: "fx", autonomy: 7 })} />);
    expect(screen.getByText("Crash: feed died")).toBeInTheDocument();
    expect(screen.getByText(/· FX · L7/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Resume" })).toBeInTheDocument(); // crashed: resume, not pause
  });
});

describe("BotControls", () => {
  it("pauses a running bot and refreshes the page", async () => {
    const { api, calls } = fakeApi({ "POST /bots/crypto-trend/pause": queued, "GET /commands/c1": command("done") });
    shell(<BotControls bot={bot()} api={api} wait={noWait} />);
    fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Paused.");
    expect(calls[0]?.headers.get("Idempotency-Key")).toBeTruthy();
    expect(router.refresh).toHaveBeenCalled();
  });

  it("reports a command that failed without a reason", async () => {
    const { api } = fakeApi({ "POST /bots/crypto-trend/pause": queued, "GET /commands/c1": command("failed") });
    shell(<BotControls bot={bot()} api={api} wait={noWait} />);
    fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    expect(await screen.findByRole("status")).toHaveTextContent("failed: unknown");
  });

  it("resumes a paused bot and reports a refusal", async () => {
    const { api } = fakeApi({
      "POST /bots/crypto-trend/resume": queued,
      "GET /commands/c1": command("failed", { error: "bot crashed again" }),
    });
    shell(<BotControls bot={bot({ status: "paused" })} api={api} wait={noWait} />);
    fireEvent.click(screen.getByRole("button", { name: "Resume" }));
    expect(await screen.findByRole("status")).toHaveTextContent("failed: bot crashed again");
  });

  it("flattens only after a confirm", async () => {
    const { api, calls } = fakeApi({ "POST /bots/crypto-trend/flatten": queued, "GET /commands/c1": command("done") });
    shell(<BotControls bot={bot()} api={api} wait={noWait} />);
    fireEvent.click(screen.getByRole("button", { name: "Flatten" }));
    expect(calls).toHaveLength(0);
    expect(screen.getByRole("dialog")).toHaveTextContent(/Other bots keep running/);
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Flatten" }));
    expect(await screen.findByText("Flattened.")).toBeInTheDocument();
    expect(calls[0]?.path).toBe("/bots/crypto-trend/flatten");
  });

  it("can back out of flatten", () => {
    const { api, calls } = fakeApi({});
    shell(<BotControls bot={bot()} api={api} wait={noWait} />);
    fireEvent.click(screen.getByRole("button", { name: "Flatten" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(calls).toHaveLength(0);
  });
});

describe("newBotProblem", () => {
  const good: NewBot = { name: "crypto-1", strategy: "trend", asset_class: "crypto", allocation: "0", max_positions: "5" };
  it.each([
    [{ name: "bad name" }, /Name/],
    [{ name: "New" }, /Name/],
    [{ strategy: "moon" }, /strategy/],
    [{ allocation: "-1" }, /Allocation/],
    [{ allocation: "1.234" }, /Allocation/],
    [{ max_positions: "0" }, /Max positions/],
    [{ max_positions: "2.5" }, /Max positions/],
  ])("rejects %o", (change, message) => {
    expect(newBotProblem({ ...good, ...change }, ["trend"])).toMatch(message);
  });
  it("accepts a valid bot", () => {
    expect(newBotProblem(good, ["trend"])).toBeNull();
  });
});

describe("CreateBotForm", () => {
  it("creates a bot, asking for a code for an allocation, then opens it", async () => {
    const { api, calls } = fakeApi({
      "POST /bots": [{ status: 403, body: { detail: REAUTH_REQUIRED } }, queued],
      "GET /commands/c1": command("done"),
    });
    shell(<CreateBotForm strategies={["pullback_mr", "trend_rotation"]} api={api} wait={noWait} />);
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "eq-1" } });
    fireEvent.change(screen.getByLabelText("Strategy"), { target: { value: "trend_rotation" } });
    fireEvent.click(screen.getByRole("radio", { name: "US stocks" }));
    fireEvent.change(screen.getByLabelText("Allocation (USD)"), { target: { value: "500" } });
    fireEvent.change(screen.getByLabelText("Max open positions"), { target: { value: "3" } });
    fireEvent.click(screen.getByRole("button", { name: "Create bot" }));
    fireEvent.change(await screen.findByLabelText("Code"), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/bots/eq-1"));
    expect(calls[0]?.body).toEqual({ name: "eq-1", strategy: "trend_rotation", asset_class: "equity", allocation: "500", max_positions: 3, limits: RATIOS });
    expect(calls[1]?.headers.get("Idempotency-Key")).toBe(calls[0]?.headers.get("Idempotency-Key"));
  });

  it("stops on invalid input and stays put when the engine refuses", async () => {
    const { api } = fakeApi({ "POST /bots": queued, "GET /commands/c1": command("failed", { error: "exceed trading capital" }) });
    shell(<CreateBotForm strategies={["trend"]} api={api} wait={noWait} />);
    fireEvent.click(screen.getByRole("button", { name: "Create bot" }));
    expect(screen.getByRole("alert")).toHaveTextContent(/Name/);
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "b1" } });
    fireEvent.click(screen.getByRole("button", { name: "Create bot" }));
    expect(await screen.findByRole("status")).toHaveTextContent(/exceed trading capital/);
    expect(router.push).not.toHaveBeenCalled();
  });

  it("asks you to start the engine when it knows no strategies", () => {
    shell(<CreateBotForm strategies={[]} />);
    expect(screen.getByText(/start the engine/)).toBeInTheDocument();
  });
});

describe("BotSettings", () => {
  it("saves allocation, autonomy and params as one command each", async () => {
    const { api, calls } = fakeApi({ "PATCH /bots/crypto-trend": queued, "GET /commands/c1": command("done") });
    shell(<BotSettings bot={bot()} api={api} wait={noWait} />);
    fireEvent.change(screen.getByLabelText("Allocation (USD)"), { target: { value: "2500" } });
    fireEvent.click(screen.getAllByRole("button", { name: "Save" })[0]!);
    expect(await screen.findByText("Allocation saved.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Autonomy"), { target: { value: "2" } });
    fireEvent.click(screen.getAllByRole("button", { name: "Save" })[1]!);
    expect(await screen.findByText("Autonomy saved.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Strategy params (JSON)"), { target: { value: '{"lookback": 30}' } });
    fireEvent.click(screen.getByRole("button", { name: "Save params" }));
    expect(await screen.findByText("Params saved.")).toBeInTheDocument();
    expect(calls.filter((c) => c.method === "PATCH").map((c) => c.body)).toEqual([
      { allocation: "2500" },
      { autonomy: 2 },
      { params: { lookback: 30 } },
    ]);
  });

  it("checks values before sending", () => {
    const { api, calls } = fakeApi({});
    shell(<BotSettings bot={bot()} api={api} wait={noWait} />);
    fireEvent.change(screen.getByLabelText("Allocation (USD)"), { target: { value: "lots" } });
    fireEvent.click(screen.getAllByRole("button", { name: "Save" })[0]!);
    expect(screen.getByRole("alert")).toHaveTextContent(/Allocation/);
    const params = screen.getByLabelText("Strategy params (JSON)");
    fireEvent.change(params, { target: { value: "{oops" } });
    fireEvent.click(screen.getByRole("button", { name: "Save params" }));
    expect(screen.getByRole("alert")).toHaveTextContent("valid JSON");
    fireEvent.change(params, { target: { value: "[1]" } });
    fireEvent.click(screen.getByRole("button", { name: "Save params" }));
    expect(screen.getByRole("alert")).toHaveTextContent("JSON object");
    expect(calls).toHaveLength(0);
  });
});

describe("bot tables", () => {
  it("list orders, trades, decisions and numbers", () => {
    render(
      <>
        <OrdersTable orders={[order({ stop_price: "48000" })]} />
        <FillsTable fills={[fill(), fill({ fill_id: "f2", side: "sell", symbol: "ETH/USD" })]} />
        <DecisionsList proposals={[proposal(), proposal({ id: "p2", research: null, symbol: "SOL/USD" })]} />
        <BotStats stats={analytics()} />
      </>,
    );
    expect(screen.getByText("0.02 of 0.02")).toBeInTheDocument();
    expect(screen.getByText("sell")).toHaveClass("text-red-400");
    expect(screen.getByRole("link", { name: /ETH\/USD · 0.5 @ \$3,000.00/ })).toHaveAttribute("href", "/proposals/p1");
    expect(screen.getByText("research: buy (4/5)")).toBeInTheDocument();
    expect(screen.getByText("75.0%")).toBeInTheDocument();
    expect(screen.getByText("0.5405")).toBeInTheDocument();
  });

  it("show a fee taken in the coin to its last unit", () => {
    render(<FillsTable fills={[fill({ fee: "0", fee_quantity: "0.0000009800" })]} />);
    expect(screen.getByText("0.00000098 BTC")).toBeInTheDocument();
  });

  it("say when there's nothing yet", () => {
    render(
      <>
        <OrdersTable orders={[]} />
        <FillsTable fills={[]} />
        <DecisionsList proposals={[]} />
        <BotStats stats={undefined} />
        <BotStats stats={analytics({ trades: 0, profit_factor: null, win_rate: null })} />
      </>,
    );
    expect(screen.getByText("No orders yet.")).toBeInTheDocument();
    expect(screen.getByText("No trades yet.")).toBeInTheDocument();
    expect(screen.getByText("No decisions yet.")).toBeInTheDocument();
    expect(screen.getAllByText("No closed trades yet.")).toHaveLength(2);
  });

  it("show dashes for a position with no stop, start time or research", () => {
    const [p] = botDetail().positions;
    render(
      <PositionsTable
        positions={[{ ...p!, stop_distance: null, opened_at: null, report_id: null }]}
        context={{ now: new Date() }}
      />,
    );
    expect(screen.getAllByText("—").length).toBeGreaterThanOrEqual(3);
    expect(screen.queryByRole("link", { name: "Thesis" })).toBeNull();
  });

  it("shows a dash for a missing profit factor", () => {
    render(<BotStats stats={analytics({ profit_factor: null })} />);
    expect(screen.getByText("—")).toBeInTheDocument();
  });
});

describe("bot sections", () => {
  it("overview: cards, an empty state or the error", async () => {
    const h = health({ bots: [botHealth(), botHealth({ bot_id: "eq-1", status: "yellow", action: "Watch it.", reason: "drifting" })] });
    shell(await BotsOverview({ load: ok([bot(), bot({ id: "eq-1" })]), health: ok(h), scores: ok(scores()) }));
    expect(screen.getByText("82/100")).toBeInTheDocument(); // only the scored bot
    expect(screen.getByText("Can take more: up to $150.00")).toBeInTheDocument();
    expect(screen.getAllByRole("article")).toHaveLength(2);
    expect(screen.getByRole("img", { name: "As backtested" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Drifting" })).toBeInTheDocument();
    expect(screen.getByText("Watch it. drifting")).toHaveClass("text-amber-300");
    cleanup();
    shell(await BotsOverview({ load: ok([bot()]), health: fail(500), scores: fail(500) }));
    expect(screen.getByRole("article")).toBeInTheDocument(); // no dot or score, still a card
    expect(screen.queryByRole("img", { name: "As backtested" })).toBeNull();
    render(await BotsOverview({ load: ok([]), health: ok(h), scores: ok(scores()) }));
    expect(screen.getByRole("link", { name: "Create your first bot" })).toHaveAttribute("href", "/bots/new");
    render(await BotsOverview({ load: fail(500), health: ok(h), scores: ok(scores()) }));
    expect(screen.getByText("Couldn't load bots: down")).toBeInTheDocument();
  });

  it("detail: positions with context, numbers, decisions, trades and settings", async () => {
    shell(
      await BotDetail({
        id: "crypto-trend",
        loadOne: ok(botDetail()),
        loadDecisions: ok([proposal()]),
        loadTrades: ok([fill()]),
        loadStats: ok([analytics({ bot_id: "other" }), analytics()]),
        loadRanking: ok(scores()),
      }),
    );
    expect(screen.getByRole("heading", { name: "crypto-trend" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Score" })).toBeInTheDocument();
    expect(screen.getByText("36.0 of 40")).toBeInTheDocument();
    expect(screen.getByText("12.7%")).toBeInTheDocument(); // to stop
    expect(screen.getByRole("link", { name: "Thesis" })).toHaveAttribute("href", "/research/r1");
    expect(screen.getByText("75.0%")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Live events" })).toBeInTheDocument();
    expect(screen.getByLabelText("Allocation (USD)")).toHaveValue("2000");
    expect(screen.getByRole("button", { name: "Delete bot" })).toBeDisabled(); // running
  });

  it("detail: partial failures and a crash", async () => {
    shell(
      await BotDetail({
        id: "crypto-trend",
        loadOne: ok(botDetail({ crashed: "boom", positions: [] })),
        loadDecisions: fail(500, "no decisions"),
        loadTrades: fail(500, "no trades"),
        loadStats: fail(500, "no stats"),
        loadRanking: fail(500, "no scores"),
      }),
    );
    expect(screen.getByText("Crash: boom")).toBeInTheDocument();
    expect(screen.getByText(/Couldn't load decisions: no decisions/)).toBeInTheDocument();
    expect(screen.getByText(/Couldn't load trades: no trades/)).toBeInTheDocument();
    expect(screen.getByText(/Couldn't load analytics: no stats/)).toBeInTheDocument();
    expect(screen.getByText(/Couldn't load the score: no scores/)).toBeInTheDocument();
  });

  it("detail: a bot the scores don't have yet", async () => {
    shell(
      await BotDetail({
        id: "crypto-trend",
        loadOne: ok(botDetail()),
        loadDecisions: ok([]),
        loadTrades: ok([]),
        loadStats: ok([]),
        loadRanking: ok(scores({ bots: [botScore({ bot_id: "other" })] })),
      }),
    );
    expect(screen.getByText(/this bot isn't in it yet/)).toBeInTheDocument();
  });

  it("detail: unknown bot or a failed load", async () => {
    const rest = { loadDecisions: ok([]), loadTrades: ok([]), loadStats: ok([]), loadRanking: ok(scores()) };
    render(await BotDetail({ id: "nope", loadOne: fail(404), ...rest }));
    expect(screen.getByText(/No bot called nope/)).toBeInTheDocument();
    render(await BotDetail({ id: "x", loadOne: fail(500), ...rest }));
    expect(screen.getByText("Couldn't load the bot: down")).toBeInTheDocument();
  });

  it("decodes the id and loads the create form", async () => {
    const ui = await BotFromParams({ params: Promise.resolve({ id: "eq%201" }) });
    expect((ui as { props: { id: string } }).props.id).toBe("eq 1");
    shell(await NewBotSection({ load: ok(["trend"]) }));
    expect(screen.getByRole("button", { name: "Create bot" })).toBeInTheDocument();
    render(await NewBotSection({ load: fail(500) }));
    expect(screen.getByText("Couldn't load strategies: down")).toBeInTheDocument();
  });
});

describe("DeleteBot (spec 013)", () => {
  const stopped = botDetail({ status: "paused", open_positions: 0, positions: [] });

  it.each([
    [botDetail(), [], "Pause the bot first."],
    [botDetail({ status: "paused" }), [], "Flatten the bot first: it holds a position."],
    [{ ...stopped, recent_orders: [order({ status: "accepted" })] }, [], "Wait for its working orders, or flatten it."],
    [stopped, [proposal()], "Approve or reject its pending proposal first."],
    [botDetail({ crashed: "boom", open_positions: 0 }), [proposal({ status: "rejected" })], null],
    [stopped, [], null],
  ])("blocker %#", (b, proposals, reason) => {
    expect(deleteBlocker(b, proposals)).toBe(reason);
  });

  it("shows why it's disabled", () => {
    shell(<DeleteBot bot={botDetail()} proposals={[]} />);
    expect(screen.getByRole("button", { name: "Delete bot" })).toBeDisabled();
    expect(screen.getByText("Pause the bot first.")).toBeInTheDocument();
  });

  it("deletes only after typing the name, then leaves the page", async () => {
    const { api, calls } = fakeApi({ "DELETE /bots/crypto-trend": queued, "GET /commands/c1": command("done") });
    shell(<DeleteBot bot={stopped} proposals={[]} api={api} wait={noWait} />);
    fireEvent.click(screen.getByRole("button", { name: "Delete bot" }));
    const dialog = screen.getByRole("dialog");
    const confirm = within(dialog).getByRole("button", { name: "Delete" });
    expect(confirm).toBeDisabled();
    fireEvent.change(within(dialog).getByLabelText(/to confirm/), { target: { value: "crypto-tren" } });
    expect(confirm).toBeDisabled();
    fireEvent.change(within(dialog).getByLabelText(/to confirm/), { target: { value: "crypto-trend" } });
    fireEvent.click(confirm);
    expect(await screen.findByText("Deleted.")).toBeInTheDocument();
    expect(calls[0]?.method).toBe("DELETE");
    expect(router.push).toHaveBeenCalledWith("/bots");
  });

  it("stays on the page when the engine refuses", async () => {
    const refused = command("failed", { error: "the bot holds a position: flatten it first" });
    const { api } = fakeApi({ "DELETE /bots/crypto-trend": queued, "GET /commands/c1": refused });
    shell(<DeleteBot bot={stopped} proposals={[]} api={api} wait={noWait} />);
    fireEvent.click(screen.getByRole("button", { name: "Delete bot" }));
    fireEvent.change(screen.getByLabelText(/to confirm/), { target: { value: "crypto-trend" } });
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));
    expect(await screen.findByRole("status")).toHaveTextContent("flatten it first");
    expect(router.push).not.toHaveBeenCalled();
  });
});
