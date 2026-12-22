# Operator dashboard

The console an operator works alarms from: a live alarm feed, what happened and where, and one-key actions. Advisory
only: it reads and annotates incidents in the alert service and has no path to plant equipment.

What each screen is for: [`docs/design/operator-dashboard.md`](../docs/design/operator-dashboard.md). How it looks:
[`DESIGN.md`](../DESIGN.md). How it is built: [`docs/standards/07-dashboard.md`](../docs/standards/07-dashboard.md).

## Run

```bash
just dashboard-mock               # made-up plants, no service needed: http://localhost:5173
just alerts & just dashboard      # the real alert service on the committed fixtures
just replay                       # the public replay: http://localhost:4173/grid-copilot/
```

With mocked data, pick a scenario in the browser console and reload: `sessionStorage.scenario = 'flood'` (also
`shift`, `empty`, `loading`, `error`, `stale`, `ack-refused`, `many`, `trend-down`, `trend-stuck`, `quiet-sensor`, `restarted`).

The browser only talks to its own origin, under `/api`. The server in front forwards to `ALERTS_URL` (default
`http://127.0.0.1:8080`) and adds the token from `ALERTS_API_TOKEN` (scope `ack`), so the token never reaches the page.

## Public replay

`replay/` is the console with recorded attacks in it, as plain files that GitHub Pages can serve (ADR 0023). The alarms
come from the real detector and alert service on HAI 21.03, which the detector was built with, so they are not a blind
test and the page says so. The explanations are examples and say so. `just record-replay`
makes the recording again. It downloads beside the code, under a heading that shows at once. The data is
CC BY-SA 4.0: see [`replay/NOTICE.md`](replay/NOTICE.md).

## Test

| Command | Checks |
|---|---|
| `just check-dashboard` | generated code, lint, types, unit and keyboard tests, unused code, bundle size, screenshots and axe in both themes, speed budgets, and the public replay as a visitor uses it |
| `just e2e` | the built console against the real alert service |
| `pnpm exec playwright test --project=ui --update-snapshots` | redraws the screenshots (Linux only; a changed one is a question for review) |

## Contracts

Consumes `alerts_api.v1` and `alert.v1`. Types are generated (`just gen`); every answer is checked with zod.

## Budgets

| | Budget | Measured (mock data, cloud container, 2026-12-21; † 2026-12-22) |
|---|---|---|
| Initial JS, gzip | 250 KB | 204 KB † |
| Initial JS of the public replay, gzip, its recording not counted | 370 KB | 347 KB † |
| First paint of the public replay, CPU slowed 4×, 10 and 1.6 Mbps | | 0.3 s and 0.5 s † |
| Public replay usable, same conditions | | 2.2 s and 5.1 s † |
| Largest paint, CPU slowed 4× | 1.5 s | 0.6 s |
| Select, acknowledge, open palette | 100 ms | 30 to 60 ms |
| Longest task scrolling 5,000 alarms | 50 ms | none over 50 ms |
| Longest task refreshing a trend and pointing at it | 50 ms | none over 50 ms |
| Chart library, gzip, loaded with the first trend | | 24 KB |

## Known limits

- One shared token: the service logs the operator's typed name, not a login.
- Only a development server (`vite`, `vite preview`) adds the token today. A production host needs a reverse proxy that
  does the same and terminates TLS.
- A trend goes back as far as the alert service's memory: 4 hours by default, and not past its last restart (ADR 0024).
