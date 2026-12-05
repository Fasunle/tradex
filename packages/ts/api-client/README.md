# @tradex/api-client

Typed TypeScript client for the Tradex FastAPI backend. The frontend uses this instead of hand-written `fetch` calls, so a backend change that breaks the frontend fails the type check.

## How it's generated
```
FastAPI app ──(python -m tradex_api.openapi_export)──> openapi.json ──(openapi-typescript)──> src/schema.ts
```
From the repo root: `pnpm generate:api-client`. CI regenerates both files and fails if the committed copies are out of date.

- `openapi.json`, `src/schema.ts`: **generated, never edit by hand.**
- `src/index.ts`: the small hand-written layer (`createTradexClient`, `getReadiness`), fully tested.

## Use
```ts
import { createTradexClient, getReadiness } from "@tradex/api-client";

const api = createTradexClient({ baseUrl: process.env.TRADEX_API_URL! });
const ready = await getReadiness(api); // { status: "ok" | "degraded", checks: {...} }
```
