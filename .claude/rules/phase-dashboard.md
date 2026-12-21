---
paths:
  - "dashboard/**"
  - "DESIGN.md"
  - "design/**"
  - "docs/standards/07-dashboard*"
---
# Operator dashboard

Binding for every change here (ADR 0020). Read before you edit, not after:

1. `docs/standards/07-dashboard.md`: architecture, state, data fetching, panel states, budgets, gates and the
   per-PR Definition of Done.
2. `DESIGN.md` and `design/tokens.json`: every colour, size, radius, shadow, duration, z-index, component and
   shortcut. Grey by default; alarm colours only in alarm glyphs; colour never the only signal (ISA-101).

Hard rules (the edit hook and `just check-frontend` block most of them):
- Tokens only. Never write a hex/rgb/oklch colour, a px/rem size, an ms duration or a z-index number in
  `dashboard/src`. Missing token? Add it to `design/tokens.json` and DESIGN.md with a reason, or ask.
- Network only in `src/api/`, key listeners only in `src/app/keymap.ts`, imports only downward
  (`app → features → ui/api/lib`), never feature to feature. Never edit `src/gen/`.
- No package outside `docs/standards/07-dashboard-deps.json`; never `pnpm add` without Francisco's OK and an ADR.
- Stay in scope: change only the files the task needs. Note unrelated problems for the PR description; do not
  fix them in passing.
- No write path to plant equipment, ever.

Use the `ui-change` skill for any UI work. Before handing back: `just check-frontend`, `just check-dashboard`,
then the `design-reviewer` and `frontend-reviewer` agents; fix their blockers.
