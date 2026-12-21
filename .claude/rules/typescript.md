---
paths:
  - "dashboard/**/*.ts"
  - "dashboard/**/*.tsx"
  - "dashboard/**/*.css"
  - "dashboard/package.json"
---
# TypeScript / React

- `strict: true`, `noUncheckedIndexedAccess`, `exactOptionalPropertyTypes`. No `any`; use `unknown` + narrowing. No non-null `!` and no `@ts-expect-error` without a written reason; never `@ts-ignore`.
- API types are generated from `contracts/` into `src/gen/` (never edit by hand); validate responses with `zod` at the fetch boundary in `src/api/`.
- Server state in TanStack Query (the SSE stream writes into its cache); URL state in router search params; local UI state in components. No effects that sync state to state; no fetching in effects.
- Function components, named exports, one per file, explicit `type Props`. Every data panel handles loading, empty, error, stale and live.
- Styling: CSS modules over the generated token variables (`var(--space-3)`, `var(--alarm-p1)`); no inline style values, no Tailwind, no CSS-in-JS.
- Accessibility: semantic elements, labelled controls, visible focus, colour never the only signal.
- pnpm only, exact version pins, Biome for format/lint, Vitest + Testing Library for units, Playwright for e2e, visual snapshots and axe.
