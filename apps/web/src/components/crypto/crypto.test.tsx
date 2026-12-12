import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { fakeApi } from "@/test/fake-api";
import { fill, portfolio } from "@/test/fixtures";

import { CandleChart } from "./candle-chart";
import { CryptoFromParams, CryptoIndex, CryptoSymbol } from "./crypto-sections";
import { MarketScreen, OrderBook, TradesList } from "./market-screen";

const chart = vi.hoisted(() => {
  const setData = vi.fn();
  const createPriceLine = vi.fn();
  const addSeries = vi.fn(() => ({ setData, createPriceLine }));
  const remove = vi.fn();
  const createChart = vi.fn(() => ({ addSeries, remove, timeScale: () => ({ fitContent: vi.fn() }) }));
  const createSeriesMarkers = vi.fn();
  return { setData, createPriceLine, addSeries, remove, createChart, createSeriesMarkers };
});
vi.mock("lightweight-charts", () => ({
  createChart: chart.createChart,
  createSeriesMarkers: chart.createSeriesMarkers,
  CandlestickSeries: "Candles",
  HistogramSeries: "Histogram",
  LineSeries: "Line",
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

const candle = (at: string, close = "101") => ({ at, open: "100", high: "102", low: "99", close, volume: "3" });
const BOOK = { at: "2026-12-07T14:00:00Z", bids: [{ price: "99", size: "1" }, { price: "98", size: "3" }], asks: [{ price: "101", size: "2" }] };
const TRADES = [
  { at: "2026-12-07T14:00:03Z", price: "100.5", size: "0.1", side: "sell" },
  { at: "2026-12-07T14:00:02Z", price: "100.4", size: "0.2", side: "buy" },
  { at: "2026-12-07T14:00:01Z", price: "100.3", size: "0.3", side: null },
];
const ok = <T,>(data: T) => async () => ({ ok: true as const, data });
const fail = (detail: string) => async () => ({ ok: false as const, status: 500, detail });

describe("CandleChart", () => {
  it("draws candles, EMA and volume, our fills as markers and stops as lines", () => {
    chart.addSeries.mockClear();
    const rows = [candle("2026-12-06T09:00:00Z"), candle("2026-12-06T09:15:00Z")];
    const { unmount } = render(
      <CandleChart rows={rows} symbol="BTC/USD" fills={[fill({ at: "2026-12-06T09:10:00Z" })]} stops={[{ price: "48000", label: "stop" }]} />,
    );
    expect(chart.addSeries).toHaveBeenCalledTimes(3);
    expect(chart.addSeries.mock.calls[2]).toEqual(["Histogram", expect.anything(), 1]); // volume pane
    expect(chart.createSeriesMarkers.mock.calls[0]?.[1]).toHaveLength(1);
    expect(chart.createPriceLine).toHaveBeenCalledWith(expect.objectContaining({ price: 48000, title: "stop" }));
    expect(screen.getByRole("img", { name: /BTC\/USD candles/ })).toBeInTheDocument();
    unmount();
    expect(chart.remove).toHaveBeenCalled();
  });

  it("copes with no candles", () => {
    render(<CandleChart rows={[]} symbol="BTC/USD" fills={[]} stops={[]} />);
    expect(chart.createSeriesMarkers).toHaveBeenLastCalledWith(expect.anything(), []);
  });
});

describe("book and trades", () => {
  it("shows both sides with depth bars", () => {
    render(<OrderBook book={BOOK} />);
    expect(screen.getByRole("table", { name: "Bids" })).toHaveTextContent("99");
    expect(screen.getByRole("table", { name: "Asks" })).toHaveTextContent("101");
    render(<OrderBook book={{ bids: [], asks: [] }} />);
    expect(screen.getByText("The book is empty.")).toBeInTheDocument();
  });

  it("colours trades by taker side", () => {
    render(<TradesList trades={TRADES} />);
    expect(screen.getByText("100.5")).toHaveClass("text-red-400");
    expect(screen.getByText("100.4")).toHaveClass("text-emerald-400");
    expect(screen.getByText("100.3")).not.toHaveClass("text-red-400");
    expect(screen.getByText("14:00:03")).toBeInTheDocument();
    render(<TradesList trades={[]} />);
    expect(screen.getByText("No recent trades.")).toBeInTheDocument();
  });
});

describe("MarketScreen", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());
  const flush = () => act(async () => {});

  it("polls candles, book and trades, and switches timeframe", async () => {
    const { api, calls } = fakeApi({
      "GET /market/crypto/BTC-USD/candles": { status: 200, body: [candle("2026-12-07T14:00:00Z")] },
      "GET /market/crypto/BTC-USD/book": { status: 200, body: BOOK },
      "GET /market/crypto/BTC-USD/trades": { status: 200, body: TRADES },
    });
    render(<MarketScreen pair="BTC-USD" symbol="BTC/USD" fills={[]} stops={[]} api={api} />);
    await flush();
    expect(screen.getByRole("table", { name: "Bids" })).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Recent trades" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /candles/ })).toBeInTheDocument();
    await act(async () => vi.advanceTimersByTime(2000));
    expect(calls.filter((c) => c.path.endsWith("/book"))).toHaveLength(2);
    expect(calls.filter((c) => c.path.endsWith("/candles"))).toHaveLength(1); // slower
    fireEvent.click(screen.getByRole("button", { name: "1d" }));
    await flush();
    expect(screen.getByRole("button", { name: "1d" })).toHaveAttribute("aria-pressed", "true");
    expect(calls.at(-1)?.query).toBe("?tf=1d");
  });

  it("says when market data is unavailable, and when the last data is stale", async () => {
    const { api } = fakeApi({
      "GET /market/crypto/BTC-USD/candles": [{ status: 200, body: [] }, { status: 503, body: { detail: "x" } }],
      "GET /market/crypto/BTC-USD/book": { status: 503, body: { detail: "x" } },
      "GET /market/crypto/BTC-USD/trades": [{ status: 200, body: TRADES }, { status: 503, body: { detail: "x" } }],
    });
    render(<MarketScreen pair="BTC-USD" symbol="BTC/USD" fills={[]} stops={[]} api={api} />);
    await flush();
    expect(screen.getByText("Order book: market data unavailable.")).toBeInTheDocument();
    expect(screen.getByText("No candles.")).toBeInTheDocument();
    await act(async () => vi.advanceTimersByTime(2000));
    expect(screen.getByText(/Trades: showing the last data/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "1d" }));
    await flush();
    expect(screen.getByText("Candles: market data unavailable.")).toBeInTheDocument();
  });

  it("explains missing daily bars", async () => {
    const { api } = fakeApi({
      "GET /market/crypto/BTC-USD/candles": { status: 200, body: [] },
      "GET /market/crypto/BTC-USD/book": { status: 200, body: BOOK },
      "GET /market/crypto/BTC-USD/trades": { status: 200, body: [] },
    });
    render(<MarketScreen pair="BTC-USD" symbol="BTC/USD" fills={[]} stops={[]} api={api} />);
    fireEvent.click(screen.getByRole("button", { name: "1d" }));
    await flush();
    expect(screen.getByText(/run `pnpm backfill`/)).toBeInTheDocument();
  });
});

describe("crypto sections", () => {
  it("index: links per symbol, empty, or the error", async () => {
    render(await CryptoIndex({ load: ok(["BTC/USD"]) }));
    expect(screen.getByRole("link", { name: "BTC/USD" })).toHaveAttribute("href", "/crypto/BTC-USD");
    render(await CryptoIndex({ load: ok([]) }));
    expect(screen.getByText(/No crypto instruments yet/)).toBeInTheDocument();
    render(await CryptoIndex({ load: fail("down") }));
    expect(screen.getByText(/Couldn't load crypto instruments: down/)).toBeInTheDocument();
  });

  it("symbol: positions in it with their stops, or the error", async () => {
    vi.useFakeTimers(); // the screen polls; keep it quiet
    render(await CryptoSymbol({ pair: "BTC-USD", portfolio: ok(portfolio()), fills: ok([fill()]) }));
    await act(async () => {}); // let the screen's first (failing, no server) polls settle
    expect(screen.getByRole("heading", { name: /Our positions \(as of 12:00 UTC\)/ })).toBeInTheDocument();
    expect(screen.getAllByText("BTC/USD").length).toBeGreaterThan(0);
    render(await CryptoSymbol({ pair: "ETH-USD", portfolio: fail("no state"), fills: fail("x") }));
    await act(async () => {});
    expect(screen.getByText(/Couldn't load positions: no state/)).toBeInTheDocument();
    vi.useRealTimers();
  });

  it("symbol: rejects a bad pair", async () => {
    render(await CryptoSymbol({ pair: "../x" }));
    expect(screen.getByRole("link", { name: "All crypto" })).toHaveAttribute("href", "/crypto");
  });

  it("from the route params", async () => {
    const el = await CryptoFromParams({ params: Promise.resolve({ pair: "BTC-USD" }) });
    expect(el.props.pair).toBe("BTC-USD");
  });
});
