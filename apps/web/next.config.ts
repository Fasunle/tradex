import type { NextConfig } from "next";

import { apiBaseUrl } from "./src/lib/env";

// Security headers for every page (ai-docs/08 §2.3). The Content-Security-Policy is set per request
// in src/proxy.ts, because it carries a fresh nonce.
const securityHeaders = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "no-referrer" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
];

const nextConfig: NextConfig = {
  poweredByHeader: false,
  cacheComponents: true,
  partialPrefetching: true,
  transpilePackages: ["@tradex/api-client"],
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
  // The browser talks to the API on this origin (spec 011 D1): /api/* goes to FastAPI, so the
  // session cookie is first-party and SameSite=Strict works. Caddy does the same in prod.
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${apiBaseUrl()}/:path*` }];
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
