import { NextResponse, type NextRequest } from "next/server";

/**
 * Runs before every page (spec 011):
 * - **Session gate:** no session cookie → `/login?next=<path>`. The API still checks the session
 *   on every call; this only avoids rendering a page that would fail.
 * - **CSP with a fresh nonce** per request (Next.js applies it to the scripts it streams). The
 *   prerendered page shell (Cache Components) is built before any request, so its scripts can't
 *   carry the nonce: its chunks load under 'self' (no 'strict-dynamic', which would block them)
 *   and its one inline script, React's reveal timer, is allowed by hash. No 'unsafe-inline' for
 *   scripts. Styles allow inline attributes because Radix and the chart set `style=""`.
 */
const SESSION_COOKIE = "tradex_session";
const PUBLIC_PATHS = new Set(["/login"]);
/** The prerendered shell's only inline script; its SHA-256 (base64) is pinned in proxy.test.ts. */
export const SHELL_SCRIPT = "requestAnimationFrame(function(){$RT=performance.now()});";
const SHELL_SCRIPT_HASH = "sha256-7mu4H06fwDCjmnxxr/xNHyuQC6pLTHr4M2E4jXw5WZs=";

export function contentSecurityPolicy(nonce: string, dev: boolean): string {
  return [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}' '${SHELL_SCRIPT_HASH}'${dev ? " 'unsafe-eval'" : ""}`,
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' blob: data:",
    "font-src 'self'",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
}

export function proxy(request: NextRequest): NextResponse {
  const { pathname, search } = request.nextUrl;
  if (!PUBLIC_PATHS.has(pathname) && !request.cookies.has(SESSION_COOKIE)) {
    const login = new URL("/login", request.url);
    login.searchParams.set("next", `${pathname}${search}`);
    return NextResponse.redirect(login);
  }
  const nonce = btoa(crypto.randomUUID());
  const csp = contentSecurityPolicy(nonce, process.env.NODE_ENV === "development");
  const headers = new Headers(request.headers);
  headers.set("x-nonce", nonce);
  headers.set("Content-Security-Policy", csp);
  const response = NextResponse.next({ request: { headers } });
  response.headers.set("Content-Security-Policy", csp);
  return response;
}

export const config = {
  matcher: [
    {
      source: "/((?!api|_next/static|_next/image|favicon.ico).*)",
      missing: [
        { type: "header", key: "next-router-prefetch" },
        { type: "header", key: "purpose", value: "prefetch" },
      ],
    },
  ],
};
