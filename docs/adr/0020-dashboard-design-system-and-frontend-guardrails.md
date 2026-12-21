# 0020 · Dashboard design system and frontend guardrails for agents

**Status:** Accepted (2026-12-21, accepted as proposed under the project's standing rule)

**Context:** The operator dashboard (standard 07) is next after Phase 4, and agents will write most of it.
Francisco wants it to follow the craft of fast, dense, keyboard-first tools such as Linear "to a t", blended with
control-room high-performance HMI practice (ISA-101), and wants the agents held to frontend gold standards with
no drift. Without guardrails an agent picks colours and sizes ad hoc, uses red/green for status, copies a
library's palette, fetches inside components, adds packages, or quietly re-baselines a failing screenshot. Each
is cheap to prevent before the first line of dashboard code and expensive to unwind after. Standard 07 already
fixed the stack (strict TS, generated contract types plus zod, TanStack Query, canvas charts, budgets, axe,
Playwright) but said nothing about the look, the architecture inside `dashboard/src`, or how agents are kept on
it.

**Decision:**
1. **`DESIGN.md` at the repo root** is the design system, with every value in **`design/tokens.json`**: colour
   roles in OKLCH for light and dark, type scale (Inter, Inter Display, JetBrains Mono), 4px spacing, radius,
   elevation, motion, density, z-index, and specs for the alarm glyph, alert row, incident panel, trend chart,
   plant mimic, command palette, keyboard map, freshness banner and panel states. Principles are taken from
   Linear's own writing on its redesigns (perceptual colour, chrome receding, structure from spacing, density,
   keyboard first), not its brand or assets. ISA-101 rules are encoded: grey by default, colour only for
   abnormal states, alarm colours reserved for alarm glyphs, every alarm coded by shape + mark + word, the four
   display levels, normal bands and embedded trends. Where the two disagree, the control-room rule wins.
2. **Two alarm priorities** map the alerts API's `severity` (`high` = P1 red square "1", `low` = P2 amber
   triangle "2"), plus a magenta dashed-circle "?" for stale data. A third priority is a contract change.
3. **Standard 07 extended** with the architecture (`app/`, `features/`, `ui/`, `api/`, `lib/`, `gen/` and a
   one-way import rule), state placement, data fetching, error boundaries, the five panel states, more budgets,
   visual snapshots and axe in the gate, required tsconfig and Biome settings, a dependency allowlist
   (`07-dashboard-deps.json`, exact pins) and a per-PR Definition of Done. Styling is CSS modules over generated
   token variables; Tailwind is dropped from the options so there is one styling path.
4. **`just check-frontend`** (in `just check`, standard library only, tested by 28 unittest cases): token
   contrast against WCAG 2.2 AA in both themes, reserved alarm hues, unique alarm shape/mark/label, no two
   tokens on one CSS variable, DESIGN.md documents every token; once `dashboard/` exists, the dependency
   allowlist and a source scan (TypeScript only; no raw colour, named colour, px/rem, ms, z-index or inline
   style literal; network only in `api/`; global key listeners only in `app/keymap.ts`; layer imports; no
   `any`, `@ts-ignore`, unexplained suppressions or `dangerouslySetInnerHTML`). A line may waive one named
   design rule with `design-allow <rule>: <reason>`.
5. **Agent structure in `.claude/`:** the dashboard rule (scoped to `dashboard/**`, `DESIGN.md`, `design/**`),
   an updated TypeScript rule, a `ui-change` skill (scope first, tokens only, tests, checks, reviews, ticked
   Definition of Done), `design-reviewer` and `frontend-reviewer` agents (the latter blocks out-of-scope files,
   new dependencies and weakened gates), the existing format-on-edit hook now runs the checker on every dashboard
   file, DESIGN.md or token file an agent writes (after formatting, exit 2 on a problem), and `guard-bash`
   blocks any `pnpm`/`npm`/`yarn`/`bun` install of a package not on the allowlist (parsed by the tested
   checker: chained commands, flags such as `-C`/`--filter`, `npm:` aliases and URLs).
6. **Planned, wired when `dashboard/` is created:** `just check-dashboard` already lists knip, build,
   size-limit and Playwright's `ui` project (visual snapshots in both themes on Linux baselines, axe at WCAG
   2.2 AA, against MSW). Those packages (`@playwright/test`, `@axe-core/playwright`, `size-limit`, `msw`,
   `knip`) are on the allowlist and are installed by the PR that creates the dashboard, so nothing unused lands
   now and the ADR 0017 hygiene gate stays green. That PR also adds `just gen`: the token generator
   (`design/tokens.json` → `src/gen/tokens.css` and `tokens.ts`, by the naming rule in DESIGN.md) and the
   OpenAPI type generation, since hand edits to `gen/` are blocked.

**Alternatives considered:**
- *Biome GritQL plugin or Stylelint for raw values:* Biome plugins cover TS/TSX only and Stylelint is another
  dependency and config; one standard-library script covers TSX and CSS the same way, runs before `dashboard/`
  exists, and also checks the token file itself. Biome still runs its own recommended and a11y rules.
- *Tailwind with a token theme:* fast to write, but its default palette and arbitrary values (`p-[13px]`) are the
  drift we want to stop, and class strings are harder to audit. The checker still rejects palette classes and
  arbitrary values in case they appear.
- *A component library (MUI, Chakra, shadcn):* brings its own look, density and colour semantics (green success,
  red error) that conflict with ISA-101; Radix primitives give accessibility without a look.
- *Copying Linear's colours and type exactly:* the brief is their principles, not their brand; and Linear's
  accent-heavy, colour-for-status choices do not suit a control room.
- *Writing the rules only in prose:* agents drift from prose. Each rule a script can see is enforced at edit
  time (hook) and at the gate; the rest go to the reviewers.

**Consequences:** Every new colour or size costs a token edit plus a DESIGN.md line, on purpose. The source scan
is regex-based, so it can miss creative spellings and can flag a rare false positive (hence `design-allow`
with a reason); the reviewers backstop it. Visual baselines are Linux-only, so a Mac run of the `ui` project
needs the Playwright container. The dependency allowlist must be edited (with an ADR) before any new package,
which slows experiments. Agents on the Mac get the hooks; CI gets `just check-frontend`.

**Verification:** `just check-frontend` passes on this branch (28 tests; 0 problems); its tests show it fails on
low-contrast text, a non-alarm colour on an alarm hue, a shared alarm shape, a theme mismatch, malformed tokens,
a CSS variable collision, an undocumented token, unlisted, aliased or unpinned packages, ten ways of installing
an unlisted package, and each source rule, and that it accepts skip links (`href="#feed"`), comments, computed
inline styles and viewport breakpoints. A code review before merge found no blockers; its should-fix items
(install-guard bypasses, barrel imports, false positives on `#feed`, missing stroke/focus tokens, the
acknowledged-alarm contrast, CSS variable naming, JS files) are fixed here. The edit hook blocked a scratch
`#fff` in `dashboard/src/ui/Row.tsx` (exit 2) and let other files pass. `just check-hygiene` stays green. The design itself
is verified when the dashboard exists: axe clean, visual baselines reviewed in both themes, and Francisco's
read of the first screens.
