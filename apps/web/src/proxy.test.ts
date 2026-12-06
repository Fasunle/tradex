import { createHash } from "node:crypto";

import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";

import { SHELL_SCRIPT, contentSecurityPolicy, proxy } from "./proxy";

function request(path: string, cookie?: string): NextRequest {
  return new NextRequest(`http://localhost:3000${path}`, cookie ? { headers: { cookie } } : {});
}

describe("proxy", () => {
  it("sends you to login, remembering where you were going", () => {
    const res = proxy(request("/proposals?status=pending"));
    expect(res.status).toBe(307);
    const to = new URL(res.headers.get("location") ?? "");
    expect(to.pathname).toBe("/login");
    expect(to.searchParams.get("next")).toBe("/proposals?status=pending");
  });

  it("lets the login page through without a session, with a CSP", () => {
    const res = proxy(request("/login"));
    expect(res.headers.get("location")).toBeNull();
    expect(res.headers.get("Content-Security-Policy")).toContain("frame-ancestors 'none'");
  });

  it("adds a fresh nonce per request when you have a session", () => {
    const a = proxy(request("/", "tradex_session=s"));
    const b = proxy(request("/", "tradex_session=s"));
    const nonceOf = (csp: string | null) => /'nonce-([^']+)'/.exec(csp ?? "")?.[1];
    expect(nonceOf(a.headers.get("Content-Security-Policy"))).toBeTruthy();
    expect(nonceOf(a.headers.get("Content-Security-Policy"))).not.toBe(
      nonceOf(b.headers.get("Content-Security-Policy")),
    );
  });
});

describe("contentSecurityPolicy", () => {
  it("allows eval only in development", () => {
    expect(contentSecurityPolicy("n", true)).toContain("'unsafe-eval'");
    expect(contentSecurityPolicy("n", false)).not.toContain("'unsafe-eval'");
    expect(contentSecurityPolicy("n", false)).toMatch(/^default-src 'self'; script-src 'self' 'nonce-n' 'sha256-/);
    const scripts = contentSecurityPolicy("n", false).split("; ").find((d) => d.startsWith("script-src"));
    expect(scripts).not.toContain("unsafe-inline");
    expect(contentSecurityPolicy("n", false)).not.toContain("strict-dynamic");
  });

  it("pins the hash of the prerendered shell's inline script", () => {
    const hash = createHash("sha256").update(SHELL_SCRIPT).digest("base64");
    expect(contentSecurityPolicy("n", false)).toContain(`'sha256-${hash}'`);
  });
});
