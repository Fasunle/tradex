# @tradex/api-client

Typed TypeScript client for the Tradex FastAPI backend. The frontend uses this instead of hand-written `fetch` calls, so a backend change that breaks the frontend fails the type check.

## How it's generated
```
FastAPI app ──(python -m tradex_api.openapi_export)──> openapi.json ──(openapi-typescript)──> src/schema.ts
```
From the repo root: `pnpm generate:api-client`. CI regenerates both files and fails if the committed copies are out of date.

- `openapi.json`, `src/schema.ts`: **generated, never edit by hand.**
- `src/index.ts`: the small hand-written layer (`createTradexClient`, `getReadiness`), fully tested.
- `src/session.ts`: browser/server clients for the dashboard (spec 011), fully tested.

## Use
```ts
import { createTradexClient, getReadiness } from "@tradex/api-client";

const api = createTradexClient({ baseUrl: process.env.TRADEX_API_URL! });
const ready = await getReadiness(api); // { status: "ok" | "degraded", checks: {...} }
```

## Dashboard session helpers (`session.ts`)
- `createBrowserClient()`: base `/api` (same origin, through the Next.js rewrite), `credentials: "same-origin"`, adds `X-CSRF-Token` from the `tradex_csrf` cookie on every non-GET request.
- `createServerClient({ baseUrl, cookie })`: for server components; forwards the incoming `Cookie` header.
- `withReauth(send, { askCode })`: sends a command with a fresh `Idempotency-Key`; on `403 re-authentication required` asks for a code and retries with `X-Reauth-TOTP` and the **same** key (up to 3 codes). Returns `{ ok, data }` or `{ ok: false, detail | cancelled }`.
- `errorDetail(error)`, `readCookie(name)`, and the cookie/header name constants.

```ts
const api = createBrowserClient();
const out = await withReauth(
  (headers) => api.POST("/proposals/{proposal_id}/approve", { params: { path: { proposal_id }, header: headers } }),
  { askCode },
);
```
