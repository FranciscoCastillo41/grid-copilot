---
paths:
  - "dashboard/**/*.ts"
  - "dashboard/**/*.tsx"
  - "dashboard/package.json"
---
# TypeScript / React

- `strict: true`, `noUncheckedIndexedAccess: true`. No `any`; use `unknown` + narrowing. No non-null `!` without a comment.
- API types are generated from `contracts/` into `src/gen/` (never edit by hand); validate responses with `zod` at the fetch boundary.
- Server state in TanStack Query; local UI state in components. No effects that sync state to state.
- Components small and typed; every data panel handles loading, empty, error and stale states.
- Accessibility: semantic elements, labelled controls, colour never the only signal.
- pnpm only, Biome for format/lint, Vitest + Testing Library for units, Playwright for e2e.
