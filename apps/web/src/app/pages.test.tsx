import { act, render, screen } from "@testing-library/react";

import { GoalsLoader } from "@/components/goals/goals-loader";

vi.mock("next/navigation", () => ({ useRouter: () => ({ replace: vi.fn(), refresh: vi.fn() }) }));
vi.mock("@/components/proposals/proposal-sections", () => ({
  ProposalInbox: () => <p>inbox</p>,
  ProposalFromParams: () => <p>detail</p>,
}));
vi.mock("@/components/bots/bot-sections", () => ({
  BotsOverview: () => <p>bots</p>,
  BotFromParams: () => <p>bot detail</p>,
  NewBot: () => <p>new bot form</p>,
}));
vi.mock("@/components/capital/capital-section", () => ({ CapitalSection: () => <p>capital</p> }));
vi.mock("@/components/research/research-sections", () => ({
  ResearchOverview: () => <p>research</p>,
  ReportFromParams: () => <p>report</p>,
}));
vi.mock("@/components/analytics/analytics-sections", () => ({
  HealthSection: () => <p>health</p>,
  MetricsFromSearch: () => <p>metrics</p>,
  ScoresSection: () => <p>scores</p>,
}));
vi.mock("@/components/journal/journal-sections", () => ({ JournalFromSearch: () => <p>journal</p> }));
vi.mock("@/components/backtests/backtest-sections", () => ({
  BacktestsOverview: () => <p>backtests</p>,
  BacktestFromParams: () => <p>backtest detail</p>,
}));
vi.mock("@/components/crypto/crypto-sections", () => ({
  CryptoIndex: () => <p>crypto list</p>,
  CryptoFromParams: () => <p>crypto screen</p>,
}));
vi.mock("@/components/capital/funding-notice", () => ({ FundingNotice: () => null }));
vi.mock("@/components/audit/audit-section", () => ({ AuditFromSearch: () => <p>audit</p> }));
vi.mock("@/components/controls/controls-section", () => ({ ControlsSection: () => <p>controls</p> }));
vi.mock("@/components/goals/goals-loader", () => ({ GoalsLoader: vi.fn(() => <p>wizard</p>) }));
vi.mock("@/components/auth/login-from-search", () => ({ LoginFromSearch: () => <p>login form</p> }));

import AnalyticsPage from "./analytics/page";
import JournalPage from "./journal/page";
import AuditPage from "./audit/page";
import BacktestPage from "./backtests/[strategy]/page";
import BacktestsPage from "./backtests/page";
import BotPage from "./bots/[id]/page";
import NewBotPage from "./bots/new/page";
import BotsPage from "./bots/page";
import CapitalPage from "./capital/page";
import ControlsPage from "./controls/page";
import CryptoSymbolPage from "./crypto/[pair]/page";
import CryptoPage from "./crypto/page";
import LoginPage from "./login/page";
import ProposalPage from "./proposals/[id]/page";
import ProposalsPage from "./proposals/page";
import ReportPage from "./research/[id]/page";
import ResearchPage from "./research/page";
import GoalsPage from "./settings/goals/page";

describe("pages frame their sections", () => {
  it("login", () => {
    render(<LoginPage searchParams={Promise.resolve({})} />);
    expect(screen.getByRole("heading", { name: "Tradex" })).toBeInTheDocument();
    expect(screen.getByText("login form")).toBeInTheDocument();
  });

  it("proposals", () => {
    render(<ProposalsPage />);
    expect(screen.getByText("inbox")).toBeInTheDocument();
    render(<ProposalPage params={Promise.resolve({ id: "p1" })} />);
    expect(screen.getByText("detail")).toBeInTheDocument();
  });

  it("journal", () => {
    render(<JournalPage searchParams={Promise.resolve({})} />);
    expect(screen.getByText("journal")).toBeInTheDocument();
  });

  it("analytics and backtests", async () => {
    render(<AnalyticsPage searchParams={Promise.resolve({})} />);
    expect(screen.getByText("health")).toBeInTheDocument();
    expect(screen.getByText("metrics")).toBeInTheDocument();
    expect(screen.getByText("scores")).toBeInTheDocument();
    render(<BacktestsPage />);
    expect(screen.getByText("backtests")).toBeInTheDocument();
    await act(async () => render(<BacktestPage params={Promise.resolve({ strategy: "trend%5Frotation" })} />));
    expect(screen.getByRole("heading", { name: "trend_rotation" })).toBeInTheDocument();
    expect(screen.getByText("backtest detail")).toBeInTheDocument();
  });

  it("crypto", async () => {
    render(<CryptoPage />);
    expect(screen.getByText("crypto list")).toBeInTheDocument();
    await act(async () => render(<CryptoSymbolPage params={Promise.resolve({ pair: "BTC-USD" })} />));
    expect(screen.getByRole("heading", { name: "BTC/USD" })).toBeInTheDocument();
    expect(screen.getByText("crypto screen")).toBeInTheDocument();
  });

  // Awaiting `params` in the page itself, outside <Suspense>, fails `next build` (cacheComponents).
  it.each([
    ["backtest", <BacktestPage key="b" params={new Promise(() => {})} />, "backtest detail"],
    ["crypto", <CryptoSymbolPage key="c" params={new Promise(() => {})} />, "crypto screen"],
  ])("%s shows its shell while the route params are pending", (_name, page, section) => {
    render(page);
    expect(screen.getByText(section)).toBeInTheDocument();
  });

  it("bots", () => {
    render(<BotsPage />);
    expect(screen.getByText("bots")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "New bot" })).toHaveAttribute("href", "/bots/new");
    render(<BotPage params={Promise.resolve({ id: "b1" })} />);
    expect(screen.getByText("bot detail")).toBeInTheDocument();
    render(<NewBotPage />);
    expect(screen.getByText("new bot form")).toBeInTheDocument();
  });

  it("capital, research and audit", () => {
    render(<CapitalPage />);
    expect(screen.getByText("capital")).toBeInTheDocument();
    render(<ResearchPage />);
    expect(screen.getByText("research")).toBeInTheDocument();
    render(<ReportPage params={Promise.resolve({ id: "r1" })} />);
    expect(screen.getByText("report")).toBeInTheDocument();
    render(<AuditPage searchParams={Promise.resolve({})} />);
    expect(screen.getByText("audit")).toBeInTheDocument();
  });

  it("controls", () => {
    render(<ControlsPage />);
    expect(screen.getByText("controls")).toBeInTheDocument();
  });

  it("goals", () => {
    render(<GoalsPage />);
    expect(screen.getByText("wizard")).toBeInTheDocument();
    expect(GoalsLoader).toHaveBeenCalled();
  });
});
