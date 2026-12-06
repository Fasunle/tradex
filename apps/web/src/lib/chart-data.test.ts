import { describe, expect, it } from "vitest";

import { toSeries } from "./chart-data";

describe("toSeries", () => {
  it("maps rows to chart points, skipping gaps in the benchmark", () => {
    const s = toSeries([
      { at: "2026-12-01T00:00:00Z", equity: "100", growth: "100", benchmark: null, drawdown: "0" },
      { at: "2026-12-02T00:00:00Z", equity: "90", growth: "90", benchmark: "101.5", drawdown: "0.1" },
    ]);
    expect(s.growth).toEqual([
      { time: Date.UTC(2026, 11, 1) / 1000, value: 100 },
      { time: Date.UTC(2026, 11, 2) / 1000, value: 90 },
    ]);
    expect(s.benchmark).toEqual([{ time: Date.UTC(2026, 11, 2) / 1000, value: 101.5 }]);
    expect(s.drawdown.map((p) => p.value)).toEqual([0, -10]);
  });

  it("drops unparseable or non-increasing times", () => {
    const row = (at: string) => ({ at, equity: "1", growth: "1", drawdown: "0" });
    const s = toSeries([row("2026-12-02T00:00:00Z"), row("2026-12-01T00:00:00Z"), row("nope")]);
    expect(s.growth).toHaveLength(1);
  });
});
