import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { report, reportSummary, scorecard } from "@/test/fixtures";

import { ReportsTable, ScorecardTable } from "./research";
import { ReportDetail, ReportFromParams, ResearchOverview } from "./research-sections";

const ok = <T,>(data: T) => async () => ({ ok: true as const, data });
const fail = (status: number, detail = "down") => async () => ({ ok: false as const, status, detail });

describe("ReportsTable", () => {
  it("lists reports with verdict, conviction and a link to each", () => {
    render(<ReportsTable reports={[reportSummary(), reportSummary({ id: "r2", symbol: "ETH/USD", verdict: "avoid", unverified_sources: 2, entry_price: null })]} />);
    expect(screen.getByRole("link", { name: "BTC/USD" })).toHaveAttribute("href", "/research/r1");
    expect(screen.getByText("buy")).toHaveClass("text-emerald-400");
    expect(screen.getByText("2 unverified source(s)")).toBeInTheDocument();
    expect(screen.getAllByText("4/5")).toHaveLength(2);
    expect(screen.getAllByText("$0.42")).toHaveLength(2); // research cost per report
  });

  it("says when there's no research", () => {
    render(<ReportsTable reports={[]} />);
    expect(screen.getByText(/No research yet/)).toBeInTheDocument();
  });
});

describe("ScorecardTable", () => {
  it("shows hit rate and excess return per horizon, with gaps", () => {
    render(<ScorecardTable scorecard={scorecard()} />);
    expect(screen.getByText(/12 reports vs SPY, as of 2026-12-05/)).toBeInTheDocument();
    expect(screen.getByText("50% / +0.4%")).toBeInTheDocument();
    expect(screen.getByText("67% / -1.2%")).toBeInTheDocument();
    expect(screen.getByText("— / —")).toBeInTheDocument();
  });

  it("copes with odd rows and says when nothing is scored", () => {
    const odd = scorecard({ benchmark: null, as_of: null, rows: [{ hit_rate: "x", avg_excess: null }] });
    render(<ScorecardTable scorecard={odd} />);
    expect(screen.getAllByText("—").length).toBeGreaterThanOrEqual(3);
    render(<ScorecardTable scorecard={scorecard({ rows: [] })} />);
    expect(screen.getByText(/No scored reports yet/)).toBeInTheDocument();
  });
});

describe("research sections", () => {
  it("overview: reports and scorecard, or their errors", async () => {
    render(await ResearchOverview({ reports: ok([reportSummary()]), scorecard: ok(scorecard()) }));
    expect(screen.getByRole("link", { name: "BTC/USD" })).toBeInTheDocument();
    render(await ResearchOverview({ reports: fail(500, "no reports"), scorecard: fail(500, "no card") }));
    expect(screen.getByText("Couldn't load reports: no reports")).toBeInTheDocument();
    expect(screen.getByText("Couldn't load the scorecard: no card")).toBeInTheDocument();
  });

  it("detail: the thesis, not found, or the error", async () => {
    render(await ReportDetail({ id: "r1", load: ok(report()) }));
    expect(screen.getByRole("heading", { name: "Bull case" })).toBeInTheDocument();
    render(await ReportDetail({ id: "nope", load: fail(404) }));
    expect(screen.getByRole("link", { name: "All research" })).toHaveAttribute("href", "/research");
    render(await ReportDetail({ id: "x", load: fail(500) }));
    expect(screen.getByText("Couldn't load the report: down")).toBeInTheDocument();
  });

  it("decodes the id from the URL", async () => {
    const ui = await ReportFromParams({ params: Promise.resolve({ id: "r%201" }) });
    expect((ui as { props: { id: string } }).props.id).toBe("r 1");
  });
});
