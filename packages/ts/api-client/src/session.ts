/**
 * Talking to the API with a session (spec 010/011).
 *
 * - Browser: same-origin `/api` (Next.js rewrites it to FastAPI; Caddy in prod), the session
 *   cookie travels on its own, and every state-changing request carries the CSRF token read from
 *   the `tradex_csrf` cookie (double submit).
 * - Server components: forward the incoming `Cookie` header to the API.
 * - Commands: one `Idempotency-Key` per user action, reused when the request is retried after a
 *   re-authentication prompt, so a retry can never queue a second command.
 */
import createClient from "openapi-fetch";

import type { TradexClient } from "./index";
import type { paths } from "./schema";

export const CSRF_COOKIE = "tradex_csrf";
export const SESSION_COOKIE = "tradex_session";
export const CSRF_HEADER = "X-CSRF-Token";
export const REAUTH_HEADER = "X-Reauth-TOTP";
export const IDEMPOTENCY_HEADER = "Idempotency-Key";
/** The 403 detail that means "ask for a fresh code and retry" (tradex_api.auth.deps). */
export const REAUTH_REQUIRED = "re-authentication required";
const REAUTH_FAILED = "re-authentication failed";
const MAX_CODE_ATTEMPTS = 3;
const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

/** A cookie's value by exact name, from `cookies` or the browser's cookie jar. */
export function readCookie(name: string, cookies?: string): string | undefined {
  const jar = cookies ?? (globalThis as { document?: { cookie?: string } }).document?.cookie ?? "";
  for (const part of jar.split(";")) {
    const [key, ...rest] = part.trim().split("=");
    if (key === name) return decodeURIComponent(rest.join("="));
  }
  return undefined;
}

export interface BrowserClientOptions {
  /** Defaults to the dashboard's own `/api` path. */
  baseUrl?: string;
  fetch?: typeof globalThis.fetch;
  /** Where the CSRF token comes from (defaults to the `tradex_csrf` cookie). */
  csrfToken?: () => string | undefined;
}

export function createBrowserClient(options: BrowserClientOptions = {}): TradexClient {
  const csrf = options.csrfToken ?? (() => readCookie(CSRF_COOKIE));
  const client = createClient<paths>({
    baseUrl: options.baseUrl ?? "/api",
    credentials: "same-origin",
    ...(options.fetch ? { fetch: options.fetch } : {}),
  });
  client.use({
    onRequest({ request }) {
      const token = SAFE_METHODS.has(request.method) ? undefined : csrf();
      if (token) request.headers.set(CSRF_HEADER, token);
      return request;
    },
  });
  return client;
}

export interface ServerClientOptions {
  baseUrl: string;
  /** The incoming request's `Cookie` header. */
  cookie?: string;
  fetch?: typeof globalThis.fetch;
}

export function createServerClient(options: ServerClientOptions): TradexClient {
  return createClient<paths>({
    baseUrl: options.baseUrl.replace(/\/+$/, ""),
    ...(options.cookie ? { headers: { cookie: options.cookie } } : {}),
    ...(options.fetch ? { fetch: options.fetch } : {}),
  });
}

/** A readable message from a FastAPI error body (`{detail: string | [{msg}]}`). */
export function errorDetail(error: unknown): string {
  if (typeof error !== "object" || error === null || !("detail" in error)) {
    return "unexpected error";
  }
  const detail = (error as { detail: unknown }).detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const msgs = detail.map((d) => (d as { msg?: unknown }).msg).filter((m) => typeof m === "string");
    return msgs.length ? msgs.join("; ") : "invalid input";
  }
  return "unexpected error";
}

/** What openapi-fetch returns for one call. */
export interface Sent<T> {
  data?: T | undefined;
  error?: unknown;
  response: Response;
}

/** Headers a command needs (the CSRF token is added by the browser client). A type alias, not an
 * interface, so it also fits plain header records. */
export type CommandHeaders = {
  [IDEMPOTENCY_HEADER]: string;
  [REAUTH_HEADER]?: string;
};

export type Outcome<T> =
  | { ok: true; data: T }
  | { ok: false; cancelled: boolean; status: number; detail: string };

export interface ReauthOptions {
  /** Ask for a fresh 6-digit code; `why` is the previous failure (null the first time). */
  askCode: (why: string | null) => Promise<string | null>;
  newKey?: () => string;
}

/**
 * Send a state-changing request with one idempotency key. If the API wants a fresh code, ask
 * for it and send the same request again with the same key (up to three codes).
 */
export async function withReauth<T>(
  send: (headers: CommandHeaders) => Promise<Sent<T>>,
  { askCode, newKey = () => crypto.randomUUID() }: ReauthOptions,
): Promise<Outcome<T>> {
  const headers: CommandHeaders = { [IDEMPOTENCY_HEADER]: newKey() };
  let sent = await send(headers);
  let why: string | null = null;
  for (let attempt = 0; attempt < MAX_CODE_ATTEMPTS; attempt += 1) {
    const detail = errorDetail(sent.error);
    if (sent.response.status !== 403 || (detail !== REAUTH_REQUIRED && detail !== REAUTH_FAILED)) break;
    const code = await askCode(why);
    if (code === null) return { ok: false, cancelled: true, status: 403, detail };
    why = REAUTH_FAILED;
    sent = await send({ ...headers, [REAUTH_HEADER]: code });
  }
  if (sent.response.ok && sent.data !== undefined) return { ok: true, data: sent.data };
  return { ok: false, cancelled: false, status: sent.response.status, detail: errorDetail(sent.error) };
}
