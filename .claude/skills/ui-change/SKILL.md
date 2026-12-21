---
name: ui-change
description: Make any change to the operator dashboard's UI (dashboard/, DESIGN.md or design/tokens.json) the way ADR 0020 requires, from scope to a ticked Definition of Done. Use for every dashboard component, panel, style, token or shortcut change.
argument-hint: "<what to change>"
---
Change: $ARGUMENTS

1. **Scope first.** Write down, before editing, the files you expect to touch and the panel states and
   shortcuts affected. Anything outside that list later is out of scope: note it, do not fix it.
2. **Read** the matching sections of `DESIGN.md` (component spec, tokens, ISA-101 alarm rules) and
   `docs/standards/07-dashboard.md` (layer, state, data rules). Name the DESIGN.md sections you followed.
3. **Tokens only.** Use `var(--…)` from `src/gen/tokens.css` and the `ui/` primitives. If a value is missing,
   add it to `design/tokens.json` and document it in DESIGN.md in the same change, with a reason; never inline.
4. **Tests with the code:** a component test per panel state (loading, empty, error, stale, live) and per new
   shortcut; a visual snapshot in light and dark for each new or changed visual state; axe on the route.
5. **Check, in this order,** and quote the real output: `just check-frontend`, `just check-dashboard`. A failing
   visual snapshot is a question (intended?), not something to re-baseline by reflex.
6. **Review:** run the `design-reviewer` and `frontend-reviewer` agents on the diff; fix every blocker and
   should-fix, then re-run step 5.
7. **PR description:** paste the per-PR Definition of Done from `docs/standards/07-dashboard.md`, each box ticked
   with its evidence, plus before/after screenshots for visual changes. Unticked box: say why, or do not open
   the PR.
