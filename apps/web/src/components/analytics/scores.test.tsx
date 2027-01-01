import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { botScore, scores, strategyScore } from "@/test/fixtures";

import { ScoresSection } from "./analytics-sections";
import { adviceText, BotRanking, BotScorePanel, StrategyRanking } from "./scores";

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

const early = botScore({
  bot_id: "fresh",
  score: null,
  advice: "too_early",
  reason: "Needs 17 more days for a score.",
  suggested_allocation: null,
  days: 1,
  trades: 1,
  total_return: null,
  max_drawdown: null,
});

describe("adviceText", () => {
  it("names the amount only when funds should change to one", () => {
    expect(adviceText(botScore())).toBe("Can take more: up to $150.00");
    expect(adviceText(botScore({ advice: "reduce", suggested_allocation: "50.00" }))).toBe("Reduce: to $50.00");
    expect(adviceText(botScore({ advice: "close", suggested_allocation: "0.00" }))).toBe("Close");
    expect(adviceText(botScore({ advice: "keep", suggested_allocation: null }))).toBe("Keep");
  });
});

describe("BotRanking", () => {
  it("keeps the API's order and shows score, money, risk and the suggestion", () => {
    render(<BotRanking bots={[botScore(), botScore({ bot_id: "loser", advice: "close", realized_pnl: "-9" }), early]} />);
    expect(screen.getAllByRole("link").map((a) => a.textContent)).toEqual(["crypto-trend", "loser", "fresh"]);
    expect(screen.getAllByText("82/100")).toHaveLength(2);
    expect(screen.getAllByText("+6.0% / 3.0%")).toHaveLength(2);
    expect(screen.getByText("-$9.00")).toHaveClass("text-red-400");
    expect(screen.getByText("Close")).toHaveClass("text-red-400");
    expect(screen.getByText("Needs 17 more days for a score.")).toBeInTheDocument();
    expect(screen.getByText("1 day")).toBeInTheDocument();
    expect(screen.getByText(/nothing here moves funds or closes a bot/)).toBeInTheDocument();
  });

  it("has an empty state", () => {
    render(<BotRanking bots={[]} />);
    expect(screen.getByText("No bots yet.")).toBeInTheDocument();
  });
});

describe("StrategyRanking", () => {
  it("shows both scores and how to get a missing backtest", () => {
    render(
      <StrategyRanking
        strategies={[
          strategyScore(),
          strategyScore({ strategy: "pullback_mr", rating: "unrated", score: null, backtest: null, backtest_ran_at: null, bots: 2 }),
        ]}
      />,
    );
    expect(screen.getByText("Good")).toHaveClass("text-emerald-400");
    expect(screen.getByText("75/100")).toBeInTheDocument();
    expect(screen.getByText("2026-12-05")).toBeInTheDocument();
    expect(screen.getByText("Not rated")).toBeInTheDocument();
    expect(screen.getByText(/pnpm walkforward --strategy pullback_mr/)).toBeInTheDocument();
    expect(screen.getByText("2 bots, 4 trades")).toBeInTheDocument();
  });

  it("has an empty state", () => {
    render(<StrategyRanking strategies={[]} />);
    expect(screen.getByText(/start the engine/)).toBeInTheDocument();
  });
});

describe("BotScorePanel", () => {
  it("shows the points behind the score and links to the bot's analytics", () => {
    render(<BotScorePanel bot={botScore()} />);
    expect(screen.getByText("82/100")).toBeInTheDocument();
    expect(screen.getByText("36.0 of 40")).toBeInTheDocument();
    expect(screen.getByText("18.0 of 20")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "All its analytics" })).toHaveAttribute("href", "/analytics?bot=crypto-trend");
  });

  it("says what is missing without a score", () => {
    render(<BotScorePanel bot={early} />);
    expect(screen.getByText("—")).toBeInTheDocument();
    expect(screen.getByText("Too early")).toBeInTheDocument();
    expect(screen.queryByText("Not just luck")).toBeNull();
  });
});

describe("ScoresSection", () => {
  it("renders both rankings or the error", async () => {
    render(await ScoresSection({ scores: async () => ({ ok: true, data: scores() }) }));
    expect(screen.getByRole("heading", { name: "Bot scores" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Strategy ratings" })).toBeInTheDocument();
    render(await ScoresSection({ scores: async () => ({ ok: false, status: 500, detail: "down" }) }));
    expect(screen.getByText("Couldn't load scores: down")).toBeInTheDocument();
  });
});
