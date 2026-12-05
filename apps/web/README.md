# @tradex/web

The Tradex dashboard: Next.js (App Router) + TypeScript + Tailwind. Web first and responsive, so it also works in mobile browsers.

## Run
```bash
cp apps/web/.env.example apps/web/.env.local    # TRADEX_API_URL, server-side only
pnpm dev:web                                   # http://localhost:3000 (start the API too: pnpm dev:api)
```

## Structure
```
src/
├─ app/                    routes only: thin pages that compose components
│  ├─ layout.tsx           <html>/<body> frame
│  ├─ page.tsx             Overview
│  └─ globals.css
├─ components/
│  ├─ layout/              app shell, sidebar
│  └─ <feature>/           one folder per feature (status, bots, crypto, analytics, ...)
├─ lib/                    non-UI code: API access, env config, navigation
└─ test/setup.ts           test environment (jest-dom matchers)
```
Rules:
- **Pages stay thin.** Data loading lives in `lib/`, UI in `components/<feature>/`.
- **Tests sit next to the code** (`*.test.ts(x)`), Vitest + Testing Library, **≥ 80% coverage** enforced.
- **Backend calls go through `@tradex/api-client`** (generated, typed). No hand-written `fetch` to the API.
- The API URL is read server-side (`TRADEX_API_URL`); nothing secret reaches the browser.

## Scripts
`dev` · `build` · `lint` · `typecheck` · `test` · `test:coverage`, or from the root via Turborepo (`pnpm test:ts`, `pnpm lint:ts`, ...).
