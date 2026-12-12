import { describe, expect, it } from "vitest";

import { depth, ema, markers, pairOf, symbolOf, toCandles } from "./market";

const row = (at: string, open: string, close: string) => ({ at, open, high: "10", low: "1", close, volume: "2" });

describe("market helpers", () => {
  it("pair names", () => {
    expect(pairOf("BTC/USD")).toBe("BTC-USD");
    expect(symbolOf("BTC-USD")).toBe("BTC/USD");
    expect(symbolOf("btc-usd")).toBeNull();
    expect(symbolOf("../etc")).toBeNull();
  });

  it("candles keep rising times and colour volume by direction", () => {
    const { candles, volume } = toCandles([
      row("2026-12-07T14:00:00Z", "5", "6"),
      row("2026-12-07T13:00:00Z", "5", "4"), // out of order: dropped
      row("garbage", "5", "4"),
      row("2026-12-07T14:15:00Z", "6", "5"),
    ]);
    expect(candles.map((c) => c.close)).toEqual([6, 5]);
    expect(volume.map((v) => v.color)).toEqual(["rgba(52,211,153,0.4)", "rgba(248,113,113,0.4)"]);
  });

  it("EMA seeded by the mean of the first period", () => {
    const pts = [1, 2, 3, 4].map((close, i) => ({ time: (i + 1) as never, close }));
    expect(ema(pts, 5)).toEqual([]);
    const out = ema(pts, 3);
    expect(out.map((p) => p.value)).toEqual([2, 3]); // mean(1,2,3)=2; 4*0.5 + 2*0.5 = 3
    expect(out[0]?.time).toBe(3);
  });

  it("markers for this symbol's fills within the chart", () => {
    const fill = (side: string, at: string, symbol = "BTC/USD") => ({ side, at, symbol, price: "100", quantity: "0.1" });
    const from = Date.parse("2026-12-07T00:00:00Z") / 1000;
    const to = Date.parse("2026-12-08T00:00:00Z") / 1000;
    const got = markers(
      [fill("sell", "2026-12-07T12:00:00Z"), fill("buy", "2026-12-07T10:00:00Z"), fill("buy", "2026-12-07T11:00:00Z", "ETH/USD"), fill("buy", "2026-12-01T00:00:00Z")],
      "BTC/USD",
      from,
      to,
    );
    expect(got.map((m) => [m.shape, m.text])).toEqual([
      ["arrowUp", "Buy 0.1 @ 100"],
      ["arrowDown", "Sell 0.1 @ 100"],
    ]);
  });

  it("depth accumulates outward", () => {
    expect(depth([{ price: "100", size: "1" }, { price: "99", size: "2.5" }]).map((l) => l.total)).toEqual([1, 3.5]);
  });
});
