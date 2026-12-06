import { describe, expect, it } from "vitest";

import { safeNext } from "./redirect";

describe("safeNext", () => {
  it("keeps same-site paths with their query", () => {
    expect(safeNext("/proposals")).toBe("/proposals");
    expect(safeNext("/settings/goals?step=2")).toBe("/settings/goals?step=2");
  });

  it.each([
    null,
    undefined,
    "",
    "https://evil.example",
    "//evil.example/path",
    "/\\evil.example",
    "javascript:alert(1)",
    "proposals",
    "/login",
    "/login?next=/x",
  ])("falls back to the overview for %s", (value) => {
    expect(safeNext(value)).toBe("/");
  });
});
