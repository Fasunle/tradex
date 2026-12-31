import { describe, expect, it } from "vitest";

import {
  botLabel,
  formatDuration,
  formatMoney,
  formatPct,
  formatQty,
  formatShare,
  percentToRatio,
  ratioToPercent,
  signOf,
} from "./format";

describe("formatMoney", () => {
  it("formats Decimal strings exactly, grouped, to cents", () => {
    expect(formatMoney("10000")).toBe("$10,000.00");
    expect(formatMoney("1234567.891")).toBe("$1,234,567.89");
    expect(formatMoney("0.005")).toBe("$0.01"); // half away from zero
    expect(formatMoney("-0.004")).toBe("$0.00");
    expect(formatMoney("-1500.5")).toBe("-$1,500.50");
    expect(formatMoney("0.1000000000000000055511151231257827")).toBe("$0.10");
  });

  it("shows a dash for missing or malformed values", () => {
    expect(formatMoney(null)).toBe("—");
    expect(formatMoney(undefined)).toBe("—");
    expect(formatMoney("1e5")).toBe("—");
    expect(formatMoney("")).toBe("—");
  });

  it("can show an explicit plus sign for P&L", () => {
    expect(formatMoney("12.3", { signed: true })).toBe("+$12.30");
    expect(formatMoney("-12.3", { signed: true })).toBe("-$12.30");
    expect(formatMoney("0", { signed: true })).toBe("$0.00");
  });
});

describe("formatPct", () => {
  it("turns ratios into percentages without floats", () => {
    expect(formatPct("0.054545")).toBe("5.5%");
    expect(formatPct("0.054545", 2)).toBe("5.45%");
    expect(formatPct("1")).toBe("100.0%");
    expect(formatPct("-0.1234", 1, { signed: true })).toBe("-12.3%");
    expect(formatPct("0.1234", 0, { signed: true })).toBe("+12%");
    expect(formatPct(null)).toBe("—");
  });

  it("accepts numbers from statistics (floats are fine there)", () => {
    expect(formatPct(0.35)).toBe("35.0%");
    expect(formatPct(Number.NaN)).toBe("—");
  });
});

describe("formatQty and signOf", () => {
  it("trims trailing zeros", () => {
    expect(formatQty("0.0200000000")).toBe("0.02");
    expect(formatQty("15.000")).toBe("15");
    expect(formatQty("12")).toBe("12");
    expect(formatQty(null)).toBe("—");
  });

  it("knows the sign of a Decimal string", () => {
    expect(signOf("-0.01")).toBe(-1);
    expect(signOf("0.000")).toBe(0);
    expect(signOf("3")).toBe(1);
    expect(signOf("junk")).toBe(0);
  });
});

describe("formatShare", () => {
  it("divides Decimal strings exactly", () => {
    expect(formatShare("1100", "10000")).toBe("11.0%");
    expect(formatShare("1", "3", 2)).toBe("33.33%");
    expect(formatShare("2.5", "0.5", 0)).toBe("500%");
    expect(formatShare("-50", "1000")).toBe("-5.0%");
    expect(formatShare("5", "0")).toBe("—");
    expect(formatShare("x", "1")).toBe("—");
  });
});

describe("percent inputs", () => {
  it("convert between ratios and percentages exactly", () => {
    expect(ratioToPercent("0.1875")).toBe("18.75");
    expect(ratioToPercent("0.10")).toBe("10");
    expect(ratioToPercent("1.5")).toBe("150");
    expect(ratioToPercent("-0.05")).toBe("-5");
    expect(ratioToPercent(null)).toBe("");
    expect(percentToRatio("18.75")).toBe("0.1875");
    expect(percentToRatio("10")).toBe("0.1");
    expect(percentToRatio("0.5")).toBe("0.005");
    expect(percentToRatio("-5")).toBe("-0.05");
    expect(percentToRatio("0")).toBe("0");
    expect(percentToRatio("ten")).toBeNull();
  });
});

describe("formatDuration", () => {
  it.each([
    [0, "0m"],
    [59_999, "0m"],
    [12 * 60_000, "12m"],
    [(2 * 60 + 5) * 60_000, "2h 5m"],
    [(3 * 24 + 4) * 3_600_000 + 59 * 60_000, "3d 4h"],
    [-5, "0m"],
  ])("%i ms → %s", (ms, text) => {
    expect(formatDuration(ms)).toBe(text);
  });
});

it("names the test trade in words and other bots by name", () => {
  expect(botLabel("test:trade")).toBe("Test trade");
  expect(botLabel("crypto-trend")).toBe("crypto-trend");
});
