# 07 · Operator dashboard (TypeScript/React) — `dashboard/`

Built after phase 4 (it needs the alerts API) and alongside phase 5 (it shows the explanations).

**Goal:** a fast, calm operator console: live sensor charts, an alert feed, incident detail with the copilot's explanation, and ack/resolve.

## Stack

- TypeScript (strict), React, Vite, TanStack Query for server state, a small router (TanStack Router or React Router). No global state library unless an ADR justifies it.
- Charts: a canvas/WebGL time-series library (e.g. uPlot or ECharts) for 1 Hz streams with thousands of points; no SVG-per-point charts on live data.
- Styling: Tailwind or CSS modules with design tokens in one file; light and dark themes.
- API types **generated** from `contracts/` (OpenAPI/JSON Schema → TS); no hand-written copies of contract types. Runtime validation with `zod` at the network boundary.
- Tooling: pnpm, Biome (or ESLint + Prettier), `tsc --noEmit`, Vitest + Testing Library, Playwright for e2e, MSW for API mocks.

## UX standards (operator-first)

- Alert feed sorted by severity then time; severity uses colour **and** icon/text (never colour alone).
- Incident view: what happened, where (process/tags), since when, the explanation with its evidence, and suggested checks. Raw data one click away.
- Every live view shows data freshness ("updated 2 s ago") and a clear degraded state when the stream or API is down.
- Loading, empty, error and stale states designed for every panel.
- Keyboard accessible; WCAG 2.2 AA contrast; screen-reader labels on charts' summaries.
- The UI has no control actions on plant equipment. Ack/resolve only changes incident state in our system.

## Performance budgets

| Metric | Budget |
|---|---|
| Initial JS (gzip) | ≤ 250 KB |
| LCP on a mid laptop | ≤ 1.5 s |
| Live chart: 20 tags × 1 h at 1 Hz | 60 fps pan/zoom, no main-thread task > 50 ms |
| Alert to visible in UI | ≤ 1 s after the alerts API emits it |

Checked with Lighthouse CI and a Playwright performance test.

## Testing

- Unit tests for formatting, state logic and data transforms.
- Component tests for every panel state (loading/empty/error/stale/live).
- Playwright e2e against the compose stack replaying an attack fixture: alert appears, explanation renders, ack works.
- axe accessibility check in CI.

## Non-negotiables

- Generated contract types only; validated at the boundary.
- No secrets in the client bundle; API keys stay server-side.
- Never hide a degraded or stale state.

## Definition of Done

- [ ] Alert feed, incident detail, live charts, ack/resolve working against the real stack
- [ ] All panel states implemented and tested; e2e green
- [ ] Budgets measured and met in CI
- [ ] Accessibility check clean
- [ ] Screenshots and a 60-second screen recording in the README for the portfolio
