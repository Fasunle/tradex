import path from "node:path";

import { coverageDefaults } from "@tradex/config/vitest";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: { "@": path.resolve(__dirname, "src") },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    coverage: {
      ...coverageDefaults,
      include: ["src/**/*.{ts,tsx}"],
      // src/components/ui: shadcn/ui components copied in by its CLI (vendored, styling only); our
      // feature components that use them are tested.
      exclude: ["src/test/**", "src/**/*.test.{ts,tsx}", "src/app/layout.tsx", "src/components/ui/**"],
    },
  },
});
