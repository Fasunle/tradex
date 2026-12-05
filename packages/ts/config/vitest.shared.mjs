// Shared Vitest coverage rules (ai-docs/10 §1): >= 80% lines, branches, functions, statements.
export const coverageThresholds = {
  lines: 80,
  branches: 80,
  functions: 80,
  statements: 80,
};

export const coverageDefaults = {
  provider: "v8",
  reporter: ["text", "json-summary", "lcov"],
  thresholds: coverageThresholds,
};
