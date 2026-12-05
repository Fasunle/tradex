# @tradex/config

Shared configuration for every TypeScript app and package in the repo.

| Export | Use it for |
|---|---|
| `@tradex/config/tsconfig/base.json` | Strict compiler defaults (no implicit any, unchecked index access, exact optional types) |
| `@tradex/config/tsconfig/nextjs.json` | Next.js apps (`apps/web`) |
| `@tradex/config/tsconfig/library.json` | Internal libraries (`packages/ts/*`) |
| `@tradex/config/vitest` | Coverage defaults: v8 provider, **80% thresholds** (ai-docs/10) |

Change rules here once instead of in each package.
