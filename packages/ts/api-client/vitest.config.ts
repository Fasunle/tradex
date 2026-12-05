import { coverageDefaults } from "@tradex/config/vitest";
import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    environment: "node",
    coverage: {
      ...coverageDefaults,
      include: ["src/**/*.ts"],
      exclude: ["src/schema.ts"], // generated types only, no runtime code
    },
  },
});
