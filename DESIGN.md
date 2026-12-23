# DESIGN.md · Operator console design system

The single source for how the dashboard (`dashboard/`, standard `docs/standards/07-dashboard.md`) looks and
behaves. Values live in [`design/tokens.json`](design/tokens.json); this file says what each one is for and the
rules around them. `just check-frontend` fails if a token is undocumented here, if a colour misses its contrast
target, or if dashboard code uses a raw value instead of a token. Decision record: ADR 0020.

**For agents.** Read this file before any change under `dashboard/`. Use only the tokens and components below.
If something you need is missing, stop: add the token to `design/tokens.json` and document it here in the same
PR, with a reason, or ask. Never invent a colour, size, radius, stroke, shadow, duration or shortcut inline. The
`design-reviewer` agent checks every dashboard diff against this file.

**Token names in code.** A generator writes `dashboard/src/gen/tokens.css` (and `tokens.ts`) from the JSON. Each
token becomes one CSS variable: dots become hyphens, so `bg.canvas` is `--bg-canvas`, `space.0.5` is
`--space-0-5`, `alarm.p1.on` is `--alarm-p1-on`, and each `type.*` token becomes three (`--type-base-size`,
`--type-base-line`, `--type-base-weight`). Themes switch the colour and shadow values under `[data-theme]`. Media
queries cannot read variables, so `@media (min-width: …)` may use a `density.viewport.*` value directly; the
checker allows exactly those. A line that truly needs a raw value carries `design-allow <rule>: <reason>`, which
waives that one rule on that line and is read by the reviewers.

It blends two sources of discipline: the craft of fast, dense, keyboard-first product tools (principles taken
from Linear's own writing on its redesigns, not its brand, name, logo or assets) and the high-performance HMI
practice used in control rooms (ISA-101 and the EPRI/Hollifield studies). Where they disagree, the control-room
rule wins: an operator under stress outranks taste.

---

## 1. Principles

1. **Grey is calm; colour means trouble.** The normal plant is grey. Saturated colour appears only for an
   abnormal state (an alarm, stale data) and is never used for decoration, branding or "running OK". There is
   no green for healthy. (HPHMI: "Gray is Good"; colour used "consistently, effectively, and sparingly".)
2. **Colour is never the only signal.** Every alarm has a shape, a number and a word as well as a colour. A
   screen printed in greyscale, or seen by a colour-blind operator, still says everything.
3. **Content leads, chrome recedes.** Navigation, headers and panels are quieter than the data. Chrome does not
   "compete for attention it hasn't earned" (Linear, 2026 refresh).
4. **Structure is felt, not seen.** Separate regions with spacing and a small step in surface lightness, not
   with lines. Borders are rare, soft and 1px.
5. **Dense, not crowded.** Show a lot at once (compact 32px rows, 13px base text) with strict alignment so the
   eye can scan. Density comes from removing noise, not from shrinking everything.
6. **Data in context.** A number is shown against its normal band and its alarm line, so an operator can judge
   "is this OK and how close is it to trouble" in about two seconds.
7. **Keyboard first, instant feedback.** Every action has a shortcut and is reachable from the command palette
   (⌘K). Interactions respond in under 100 ms; acknowledgements are optimistic.
8. **Advisory only.** Nothing on screen commands plant equipment. Ack, verdict and resolve change incident state
   in our system only. The copilot's text is labelled as advice.

## 2. Colour

Colours are written in OKLCH, a perceptual space where equal lightness looks equally light, so the two themes
are tuned as a set rather than colour by colour (Linear moved its themes to LCH for this reason). The neutrals
are a warm, barely tinted grey (hue 85, chroma ≤ 0.006): a cool blue-grey looks clinical and a warmer one muddy.
The light theme's canvas is a light grey, not white, to cut glare on control-room monitors.

### 2.1 Neutral roles

| Token | Light | Dark | Use |
|---|---|---|---|
| `bg.canvas` | L 0.935 | L 0.180 | App background behind panels. |
| `bg.surface` | L 0.962 | L 0.205 | Panels: alert feed, plant view, copilot. |
| `bg.raised` | L 0.982 | L 0.245 | Overlays: command palette, popovers, menus, toasts. |
| `bg.hover` | L 0.905 | L 0.250 | Row or control under the pointer. |
| `bg.selected` | L 0.885 | L 0.285 | Selected row (with the accent bar, never alone); the sidebar line in use (with medium weight). |
| `border.subtle` | L 0.880 | L 0.280 | The hairline between panes, rare dividers inside a panel. Decorative only. |
| `border.strong` | L 0.780 | L 0.380 | Edges where spacing cannot separate; keycaps. |
| `border.control` | L 0.580 | L 0.560 | Edges of buttons, form inputs, checkboxes, toggles (3:1 against every background). The feed's filter has none: its text names it. |
| `text.primary` | L 0.230 | L 0.930 | Values, titles, row text. |
| `text.secondary` | L 0.400 | L 0.760 | Labels, units, secondary columns. |
| `text.tertiary` | L 0.480 | L 0.660 | Timestamps, metadata, placeholders. Still AA (≥ 4.5:1) on every background. |
| `accent` | blue L 0.48 | blue L 0.70 | Focus ring, selected-row bar, links. Interaction only, never state. Low chroma, far from alarm hues. |

### 2.2 Process and chart roles

| Token | Use |
|---|---|
| `process.line` | Pipes and signal lines on the plant mimic (`stroke.pipe` wide). |
| `process.equipment` | Fill of vessels, pumps, valves, heat exchangers. Same grey whatever the equipment state. |
| `process.equipment-edge` | Outline of equipment (`stroke.line` wide). |
| `range.normal` | The normal operating band behind a value, bar or trend. A faint blue-grey, the one tint allowed in normal operation, because it encodes "good" without shouting. |
| `trend.primary` | The main line on a trend chart. |
| `trend.secondary` | Comparison lines (previous period, model expectation); always dashed as well as lighter. |

### 2.3 Alarm roles (ISA-101 and ISA-18.2)

Alarm colours are reserved: `just check-frontend` fails if any other colour token sits within 40° of an alarm hue
with visible chroma. They appear only inside the alarm glyph and the thin severity bar on an alert row, never as a
panel, row or text background, never on a value or on equipment.

| Token | Priority | Shape | Mark | Word | API `severity` |
|---|---|---|---|---|---|
| `alarm.p1` with `alarm.p1.on` | 1 | filled square | `1` | HIGH | `high` |
| `alarm.p2` with `alarm.p2.on` | 2 | filled triangle | `2` | LOW | `low` |
| `alarm.stale` with `alarm.stale.on` | data quality | dashed circle | `?` | STALE | stream or API down, data older than its freshness limit |

`alarm.p1` is red, `alarm.p2` is amber, `alarm.stale` is magenta (bad data is not a process alarm, so it gets a
hue of its own). `alarm.*.on` is the colour of the mark inside the glyph (≥ 4.5:1 on its fill). `alarm.edge` is
the glyph's 1px outline, ≥ 3:1 on every background, so amber on light grey is still a visible shape.

Alarm states (the glyph never changes shape, so priority stays readable in every state):

| State (alerts API) | Glyph | Row |
|---|---|---|
| Active, unacknowledged | Filled | Severity bar shown; text `text.primary`, `font.weight.medium`; under the heading New |
| Active, acknowledged | Filled (unchanged, so priority stays readable) | No severity bar; regular weight; under the heading Acknowledged |
| Cleared (`end_reason` set), not yet resolved | Same shape as an outline in `text.tertiary`, mark in `text.tertiary` | Under the heading Cleared: when, and "lasted 94 s" |
| Resolved | Same grey outline as Cleared, so its priority stays readable | Only in the Resolved view and other history, newest first |

The glyph is either filled in its alarm colour (with `alarm.edge` and `alarm.*.on`, all contrast-checked) or a
grey outline. It is never an alarm-coloured outline or an alarm-coloured mark on the background: amber on light
grey and dark red on near-black both fail contrast.

No flashing or pulsing. ISA-101 allows flashing for unacknowledged alarms, but with one or two priorities and a
feed sorted by priority it adds stress without information, and it breaks `prefers-reduced-motion`. Adding a
priority (for example a P3) is a contract change (`alert.v1` severity) and needs an ADR.

### 2.4 Rules

- Normal is grey, including "running", "open", "on". State words (RUNNING, STOPPED, OPEN, CLOSED) are text next
  to the equipment, in `text.secondary`.
- No green anywhere. No red or amber outside alarm glyphs and severity bars.
- Never signal an alarm by recolouring a value, a background or a piece of equipment. Put the glyph next to it,
  with a 1px `process.line` leader if the target is ambiguous.
- Charts use greys plus line style (solid, dashed, dotted) and direct labels at the line end, never a categorical
  rainbow. At most four series per chart.
- Opacity is not a colour tool: do not fade alarm colours to make "softer" variants.

## 3. Typography

| Token | Value | Use |
|---|---|---|
| `font.family.sans` | Inter 4 (variable), system fallback | All UI text. Self-hosted, no font CDN. |
| `font.family.display` | Inter, whose optical size axis draws the display shapes at these sizes by itself. Never "Inter Display" by name: it is not shipped, so only machines that have it installed would show it | Only `type.heading` and `type.kpi`. |
| `font.family.mono` | JetBrains Mono, system mono fallback | Tag names (`P1_FT03`), ids, raw values in the raw-data view. |
| `font.weight.regular` | 400 | Body. |
| `font.weight.medium` | 510 | Row titles, unacknowledged alarms, labels in micro size. |
| `font.weight.semibold` | 590 | Panel titles, headings. Never bold (700) in the UI. |

| Token | Size / line | Use |
|---|---|---|
| `type.micro` | 11 / 16, medium | Column headers, glyph marks, keyboard hints. Uppercase only for alarm words. |
| `type.small` | 12 / 16 | Metadata, timestamps, units. |
| `type.base` | 13 / 20 | Default UI text, rows, controls. |
| `type.prose` | 14 / 22 | The copilot's explanation and other paragraphs, max 72 characters per line. |
| `type.title` | 15 / 22, semibold | Panel titles. |
| `type.heading` | 20 / 28, semibold | The incident's title, or a page heading: one per view. |
| `type.kpi` | 28 / 34, medium | Level 1 overview numbers, and the reading in the tag view (8.13). |

Every number uses tabular figures (`font-variant-numeric: tabular-nums`) so live values do not jitter. Values
always carry units (`4.21 bar`, `88.0 °C`, `1,204 L/h`) unless the plant's documents give none, right-aligned in columns. Timestamps: relative for
recency in feeds ("2 min ago", with the absolute time in a tooltip and `<time datetime>`), absolute 24-hour
time with seconds in incident detail. Sentence case everywhere except alarm words.

Every time about a plant is in that plant's own zone (`time_zone` in the service), so it matches the clock on site and
in its logs. Where it differs from this console's, the title block of the alarm, tag or diagram says whose it is ("Seoul
time"), as do the overview, a row that shows a time instead of an age, and the announcement of a new alarm; with no zone
known it says "this console's time". Text that leaves the console always names the zone, or its offset ("GMT+09:00").
The OT security pack is in UTC. The moment this console lost its connection is in this console's time, and says so.

## 4. Space and layout

A 4px grid. Use the steps, never a value in between.

| Token | Value | Typical use |
|---|---|---|
| `space.0` | 0 | Reset. |
| `space.0.5` | 2px | Glyph-to-mark nudges, hairline gaps. |
| `space.1` | 4px | Icon to label. |
| `space.1.5` | 6px | Chip padding. |
| `space.2` | 8px | Row horizontal padding, gaps between inline items. |
| `space.3` | 12px | Panel inner padding (compact). |
| `space.4` | 16px | Panel inner padding, gaps between groups. |
| `space.5` | 20px | Section spacing in incident detail. |
| `space.6` | 24px | Between panels' content blocks. |
| `space.8` | 32px | Empty-state padding. |
| `space.10` | 40px | Page margins on Level 1. |
| `space.12` | 48px | Large empty states. |

### 4.1 Display hierarchy (ISA-101 levels)

| Level | View | Content |
|---|---|---|
| 1 Overview | Fleet | One card per plant: alarm counts by priority (glyph + number), data freshness, KPIs in `type.kpi`. No actions. |
| 2 Unit | Plant console (default) | Three panes: alert feed (`density.pane.feed`), plant mimic with embedded trends (flex), copilot (`density.pane.copilot`). Left nav at `density.pane.nav`, collapsible to icons. |
| 3 Detail | Incident / subsystem | Incident panel replaces the mimic; subsystem mimic (P1 to P4) with its trends. |
| 4 Diagnostic | Tag | One tag: long trend, normal band, the alarms it stood out in, raw 1 Hz values (8.13). |

The minimum supported viewport is `density.viewport.min`; below it panes stack, nothing is hidden. Opening a
detail never covers the alert feed: an operator always sees new alarms arrive.

## 5. Shape, elevation, borders

| Token | Value | Use |
|---|---|---|
| `radius.sm` | 4px | Chips, keyboard hints, glyph (square). |
| `radius.md` | 6px | Buttons, inputs, rows on hover. |
| `radius.lg` | 8px | Panels, command palette, popovers. |
| `radius.full` | pill | Toggles and avatars only. |
| `shadow.overlay` | ring + soft drop | Only for things floating above content: palette, popover, menu, toast. Panels have no shadow. |
| `stroke.line` | 1.5px | Equipment outlines, icon strokes, the main trend line. (1px hairlines need no token.) |
| `stroke.bar` | 2px | The severity bar and selection bar on a row. |
| `stroke.pipe` | 2px | Pipes and signal lines on the plant mimic. |
| `focus.ring` | 2px | Width of the focus outline, in `accent`. |
| `focus.offset` | 2px | Gap between the focused element and its ring. |

Elevation is mostly lightness: canvas, surface, raised, each a step lighter in both themes. The panes share one
surface, split by a hairline: never a grid of floating cards. No gradients, no
glass, no 3D bevels on equipment (HPHMI: no 3D or decorative animation).

## 6. Motion

| Token | Value | Use |
|---|---|---|
| `motion.duration.instant` | 0ms | Selection, state changes, data updates. Live data never tweens. |
| `motion.duration.fast` | 100ms | Hover and press feedback: the background eases in. |
| `motion.duration.base` | 150ms | Overlay in (palette, popover). Out is instant. |
| `motion.duration.slow` | 200ms | The sidebar folding and unfolding, and the detail sliding in when it opens. The ceiling: nothing animates longer. |
| `motion.ease.out` | cubic-bezier(0.25, 1, 0.5, 1) | All motion. |

Motion explains where something came from, and never delays reading an alarm:

- The detail moves `space.6` when it opens and does not fade, so its readings are legible from the first frame.
  Closing it is instant.
- Going from one alarm to the next is instant, by keyboard or by click, and so is the feed: a new, moved or
  acknowledged row is in its place at once. Operators do this hundreds of times a shift, and a row that glides is a
  row that cannot be read or clicked.
- Alarm glyphs, counts, ages, readings and copilot text never animate.

Under `prefers-reduced-motion: reduce` every duration is `motion.duration.instant`. No skeleton shimmer, no
spinners for anything under 300 ms (show nothing; then a static skeleton).

## 7. Density and stacking

| Token | Value | Use |
|---|---|---|
| `density.row.compact` | 32px | Default row height: tag tables, menus. |
| `density.row.comfortable` | 40px | Optional user setting; also touch screens. |
| `density.row.feed` | 48px | Alert feed rows, on two lines: a `density.pane.feed` column cannot hold tag, meaning, plant, state and age on one line without cutting the meaning off. |
| `density.control.sm` | 24px | Inline buttons in rows, chips. Also the minimum target size (WCAG 2.5.8). |
| `density.control.md` | 28px | Default buttons and inputs. |
| `density.icon.sm` | 14px | Icons inside rows and nav. |
| `density.icon.md` | 16px | Icons in headers and buttons. |
| `density.glyph.alarm` | 16px | Alarm glyph, always this size in rows; may scale up on the mimic, never down. |
| `density.mimic.unit` | 8px | The grid the plant diagram is drawn on (8.5): 100 across fit beside the feed at `density.viewport.min`. |
| `density.chart.strip` | 56px | One trend strip (8.4). Four stack in the height of one ordinary chart. |
| `density.chart.tall` | 200px | The one chart of the tag view (8.13), where the shape is what the operator came for. |
| `density.chart.axis` | 48px | The space left of a trend for its scale, the same on every strip so their times line up. |
| `density.chart.times` | 24px | The row of times under the lowest strip. |
| `density.pane.nav` | 220px | Left navigation. |
| `density.pane.nav-collapsed` | 48px | Left navigation as icons only, below `density.viewport.wide`, so the incident keeps a readable width. |
| `density.pane.feed` | 360px | Alert feed. |
| `density.pane.copilot` | 400px | Copilot panel. |
| `density.pane.palette` | 640px | Command palette width. |
| `density.viewport.min` | 1280px | Smallest layout without stacking. |
| `density.viewport.wide` | 1440px | From here up the navigation shows labels. |
| `z.base` | 0 | Content. |
| `z.sticky` | 10 | Sticky headers in lists. |
| `z.overlay` | 100 | Popovers, menus. |
| `z.palette` | 200 | Command palette and its scrim. |
| `z.toast` | 300 | Toasts (never used for alarms: alarms go to the feed). |

## 8. Components

Each component lives once in `dashboard/src/ui/` (presentational) or its feature folder, has a test for every
state below, and a visual snapshot in both themes.

### 8.1 Alarm glyph

`density.glyph.alarm` square box. Shape per priority (2.3), mark centred in `type.micro`, fill `alarm.<p>`, mark
`alarm.<p>.on`, outline `alarm.edge`. The triangle fills the box and its mark is 0.8 of that size, so it stays inside
the sides. Has `role="img"` and an accessible name: "Priority 1 alarm, high". Used
everywhere an alarm appears; nothing else may draw alarm colour.

### 8.2 Alert row (feed)

Height `density.row.feed`, padding `space.2`. Severity bar (`stroke.bar`) in the alarm colour while unacknowledged;
glyph; then two lines. Line one: top tag in mono plus what it measures (`text.primary`, truncated, full text in the
incident) and the relative time (`text.tertiary`, right-aligned; the time it opened when the plant's data is stale or the stream is down, with the date only when that was another day or the plant's data is stale). Line two: the stale glyph if either stopped, plant, process and duration ("94 s",
tabular, once it has ended) in `text.secondary`. The state is not repeated in words on every row: the section heading,
weight, bar and glyph show it, and screen readers hear it. Hover `bg.hover`; selected
`bg.selected` plus a `stroke.bar` `accent` bar on the inside edge (selection is never colour alone either).

Three sections with a count: New, Acknowledged, Cleared. Inside each, sorted by priority, then newest first. When a
new alarm lands above what the operator is reading, the scroll position moves with it, so the row under the pointer
stays put, and a button says how many alarms are above.

**Burst group row** (more than 10 alarms in 10 minutes, `docs/design/operator-dashboard.md` 3.2): same height and
anatomy; the glyph is the highest priority inside, the title "Boiler: 6 alarms", line two the plant and a count per
priority. It opens in place. Acknowledging acts on one alarm at a time; there is no bulk acknowledge.
The panel header counts the burst. While the stream is down it does not, but the groups stay.

### 8.3 Incident panel

Header: glyph, priority word, title, plant, "since 13:21:42, Seoul time (4 min)", state, and actions with their shortcut
hints (Ack `A`, Verdict `V`, Resolve `R`). The title is `type.heading`; a button that cannot be used is not shown. Then, in order, each section under a quiet
`type.small` medium `text.secondary` label, so the title and the readings lead:
1. **What happened**: first the control checks that failed, worst first and at most three (ADR 0030): what does not add up
   in `type.prose`, and under it in `type.small` `text.secondary` the reading, what it should have been and the time it was read. Then one
   sentence from the alert (score over its line, duration). A detector without checks has only that sentence.
2. **Where**: the top tags, each as a value row: tag, what it measures, the reading with unit, a horizontal bar with
   the `range.normal` band (training mean ± 2 standard deviations) and a marker at the reading, and the deviation in
   standard deviations. A tag inside its band but ranked high says why it is listed: it is out of step with the
   other sensors, or a failed check compares it. The
   alarm line belongs to the plant's score, not to a tag, so it is never drawn on a tag's bar.
3. **Trend**: the plant's score and up to three top tags as trend strips (8.4), from ten minutes before the alarm to five
   after it cleared, or to now while it lasts.
4. **History**: the incident's events (opened, acknowledged by, verdict, resolved) in `type.small`.

Resolve appears once the incident has cleared (the API answers 409 before that). Verdict and Resolve open a popup under
their button: it covers neither the feed nor the title, and the console behind it stays live. Verdict is one key (`1`, `2`,
`3`) and can be changed later. Resolve holds a log entry already drafted from the incident's facts, for the operator to
edit; `⌘Enter` saves it. What the operator typed is kept if the popup closes, and focus goes back to where it was.

### 8.4 Trend chart

Canvas (uPlot), never SVG per point. Background `bg.surface`; gridlines `border.subtle`, horizontal only, at the
values that mean something: the edges of normal or the alarm line, then the highest and lowest reading; axis
text `type.micro` `text.tertiary`; series `trend.primary` (`stroke.line`) and `trend.secondary` (1px, dashed);
the normal band as a `range.normal` fill behind the line; the alarm line as a 1px dashed `text.secondary` rule
with a label. Time above the alarm line is marked by an alarm-coloured segment under the x-axis **and** a glyph
at its start (colour plus shape); once the alarm has cleared both are grey. Series are
labelled directly, at the right edge or, on strips, above the plot; no legend box. Every chart has a text summary
for screen readers ("P1_FT03 rose from 4.2 to 6.8 bar between 13:21 and 13:23; normal 3.9 to 4.6"). Live charts
follow the 60 fps budget in the standard and show the freshness stamp.

Readings in different units never share a scale. They stack as **strips** `density.chart.strip` high on one time axis,
each with its name, meaning and last reading above it, and the alarm's window shaded `bg.selected` through all of them.
The normal band stays on top of the shading, so the window's start and end are also ruled in `border.strong` through both.
A last reading that is older than the chart's end says when it was read. Pointing at one second marks it on every strip
and shows each reading at that second; the line under the strips takes focus, and `←` `→` (`Shift` for a minute), `Home`,
`End` and `Esc` do the same from the keyboard. When one step covers several
seconds the line widens to span the lowest and highest of them, so a spike is never averaged away. A step without a
reading is a gap: never a line across it, never a zero.

### 8.5 Plant mimic

A flat 2D diagram of a process, in place of the incident, with one tab per process of the plant. Pipes
`process.line` at `stroke.pipe`, flow direction by small arrowheads; equipment in `process.equipment` with
`process.equipment-edge`; labels `type.small`. Each measured value sits next to its instrument: tag in mono,
value and unit, and a small analog bar with its normal band. Alarms appear as glyphs beside the instrument. No
animation of flow, no colour fill for state, no photos or 3D. Clicking an instrument opens its Level 4 view.

Only the boiler has a diagram: it is the only process whose piping the dataset publishes. The others, and the boiler
tags with no place on the drawing (setpoints, commands), are a table with the same readings and bars; a diagram we
would have to guess at is worse than none. A glyph marks the tag that leads an alarm still going. An instrument that has
said nothing for 15 seconds reads "No reading". Inside a tank it stands on a `bg.surface` plate, because the
band would not stand out against the equipment in grey.

It opens from a plant's name in the overview, from "plant · process" under an alarm's or tag's title, with `D`, or from
the palette. Words that lead somewhere are underlined in `border.control`, in the text colour on hover.

### 8.6 Command palette

Opens with ⌘K / Ctrl K from anywhere, in the top third of the screen, `density.pane.palette` wide, `bg.raised`,
`shadow.overlay`, `radius.lg`, over a transparent scrim that only catches clicks: the alarms
behind stay readable. One input; results grouped (Go to, Alerts, Plants, Tags, Actions)
and ranked by the current view, tags only once something is typed; each result shows its shortcut on the right. Fuzzy match, arrow keys and Enter,
Esc closes and returns focus. Every command in the app is in the palette; the palette is the contract that
nothing is mouse-only.

### 8.7 Keyboard map

One registry, `dashboard/src/app/keymap.ts`, owns every global shortcut; no component adds a window or document
key listener. Keys that belong to a focused widget (arrow keys and Enter inside the palette's list, Esc in an
input) are handled by that widget's own `onKeyDown`. Shortcuts are single keys when focus is not in a text field. The `?` key shows them all.

| Keys | Action |
|---|---|
| `⌘K` / `Ctrl K` | Command palette |
| `J` / `K` | Next / previous alert in the feed |
| `N` | Next new (unacknowledged) alarm |
| `Enter` | Open the selected alert (moves focus into it) or burst group; with a tag, a diagram or the handover open, go back to what is behind it |
| `Esc` | Close the top overlay, then the tag, then the diagram or the handover, then the alarm |
| `A` | Acknowledge the selected alert |
| `V` | Record a verdict (real / false alarm) |
| `R` | Resolve (only once cleared) |
| `L` | Go to the selected alert's trend: the score and its top tags |
| `D` | The plant diagram: of the open tag's or alarm's process, else of the first plant |
| `T` | Open the selected alert's top tag in its own view |
| `,` / `.` | Tag view: look earlier / later by half a screen |
| `0` | Tag view: follow the newest reading |
| `1` / `2` / `3` | Tag view: show 10 minutes / 1 hour / 4 hours |
| `E` | Focus the copilot explanation |
| `C` | Write a message for the field |
| `S` | Write a pack for OT security |
| `G` then `A` | All active alarms |
| `G` then `O` | Overview of every plant |
| `G` then `H` | Shift handover |
| `[` | Fold or unfold the sidebar |
| `G` then `T` | Switch light or dark |
| `/` | Filter the feed |
| `?` | Keyboard help |

A new shortcut is added to this table in the same PR, must not collide, and must have a palette entry.

### 8.8 Freshness and degraded state

Every live panel header shows "Updated 2 s ago". When data is older than twice its expected interval, or the
stream drops, a borderless `bg.hover` banner spans the panel: the `alarm.stale` glyph, "STALE", what is stale and since when, and
"Retrying in 5 s". Values in a stale panel stay visible under the banner, with the time they were read;
nothing is counted from them (no ages, no "still in alarm"). While the stream is down the browser tab says STALE too. They are never blanked and never shown as if live. A degraded state is never hidden (standard non-negotiable).

### 8.9 Panel states

Every data panel has five designed states: **loading** (static skeleton in the final layout, no layout shift, shown only after twice `motion.duration.base`),
**empty** ("No active alarms. Last alarm 3 h ago." in `text.secondary`, no illustration), **error** (what failed,
the request id, a Retry button), **stale** (8.8), and **live**.

### 8.10 Sidebar

`density.pane.nav` wide on `bg.canvas`, no border, `density.control.md` lines: the quietest thing on screen. Top to
bottom: search (the palette), overview, shift handover, the alarm views with counts, every plant with its worst alarm's glyph, its
count and the stale glyph if its data stopped, then shortcuts, fold and the operator's name. `[` folds it to
`density.pane.nav-collapsed`: icons with tooltips, and a plant in alarm or stale shows its marks, full size, in place
of its icon. The line in use has `bg.selected` and medium weight. Shortcuts appear on hover and
focus. Resolved has no count: nobody is waiting on it. A count that is not known is left out,
never shown as 0. It folds by itself below
`density.viewport.wide` until the operator chooses. Narrowing the feed to a view or plant never hides a new alarm
silently: the feed says how many are outside the view, with a button to show them.

### 8.11 Copilot pane

Beside the incident, `density.pane.copilot` wide, always labelled "Advisory · model, time". In the order an operator
needs it: the likely cause as a `type.title` with its confidence in words, the summary in `type.prose`, **Seen before**
(earlier alarms on the plant that share a tag, their verdict and how long they lasted; each opens), **Evidence** (each
claim followed by where it came from), **Check** (numbered steps with a checkbox, kept on this screen only and never a
plant command), and what would rule the cause out. A possible cyberattack adds who decides: OT security.

Its states are said in words and never hide the rest of the screen: "Explanation pending", "No explanation was
written", "No checked answer" (the copilot's fallback: the raw alarm, no confidence shown), "Cause unknown", an answer
written before the alarm last came back or got worse, and an answer in a format this console cannot read.

The footer holds **Field message** (`C`) and **OT security pack** (`S`): text ready to read out or paste, editable,
labelled "not sent". They follow the facts until the operator edits them, give the time of every reading, and say when
the data has stopped. The console sends nothing; a person does.

### 8.12 Replay bar

Only on the public replay (ADR 0023), above the console and never part of it. First line: that this is a recording, the
plant time and which attack. Second line: what the attackers did and where the detector stands, "Under way, no alarm
yet", "Alarm 50 s after it began", "Alarm 1 s before the labelled
start" or "Missed". The first line also says that the detector was built with these attacks in view, and the last attack
ends with its result on attacks it had not seen. Buttons: **Pause**, **Speed**, **Next attack**, **About** (what is real,
what is not, whose data). Each attack ends with time standing still until the visitor moves on. `bg.raised` with a
`border.strong` hairline below; no alarm colours, because it is not an alarm. It is outside the console, so its buttons
are deliberately not in the keymap or the palette. The feed says "Recording" where it says "Live" elsewhere, and times
are the testbed's (Korea), so they match the dataset's manual.

### 8.13 Tag view

One tag in place of the incident and the copilot; the feed stays. It opens from a tag's name in **Where**, from the
plant diagram (8.5), with `T`, or from the palette, and its address holds the tag and the time shown, so it can be sent to a colleague. In order:
1. The tag and what it measures in `type.heading`, plant, process and whose time it is under it, and a button back to where it was opened.
2. **The time shown**: 10 minutes, 1 hour or 4 hours, **Earlier**, **Later** and **Latest**. These stay when the trend
   fails, so a bad window can always be left.
3. **The reading** in `type.kpi` with the second it was taken, its bar against normal, and how far off it is. Pointing at
   the trend changes this line; there is no tooltip.
4. **The trend**, `density.chart.tall` high. It follows the newest reading until the operator goes back, by dragging it
   or with the buttons, and the line under it always says which: "Following the newest reading" or "Looking back". Every
   alarm the tag stood out in is shaded and marked under the axis as in 8.4.
5. **Its alarms**, newest first, with how long each lasted and its verdict; each opens. Beside it **Second by second**:
   the last minute on screen as numbers.

An alarm behind the tag view is out of sight, so nothing can be recorded about it until the operator goes back.

### 8.14 Shift handover

In place of the incident and the copilot; the feed stays. It writes itself from the incident log for the last 8 or 12
hours of each plant's own clock, in the order the next shift needs: data problems, still in alarm, cleared and waiting
to be resolved, suspected cyberattack (what the copilot said, "Not confirmed" until a person gives a verdict), and resolved
ones that ended in those hours. Each line is the alarm glyph, its word (HIGH, LOW, STALE) in `type.micro`, the tag in
`font.family.mono` and what it measures; under it where, since when with the date, whose time and who has it. It opens
the alarm, whose title takes the focus. A list that could not be read says so with **Read again**, and one that looked at only some alarms says
what it left out: "The copilot suspects none" appears only when every explanation was read and named a cause. On a silent plant nothing is said to be still going without "May have ended".

Under it the operator writes notes and ticks three lines, then **Copy** (plain text) or **Print**. The service has
nowhere to store them, so the page says that they stay in this browser tab. The tab can outlive the shift: notes say who
wrote them and when, and ticks hold for an hour and only for whoever set them. These controls are reached with Tab. Print always uses the light theme and
leaves out the feed, the sidebar and the buttons, and adds who hands over and when.

## 9. Icons

One stroke icon set at `stroke.line`, `density.icon.sm` / `density.icon.md`, in `text.secondary` (or `text.primary`
when active). Icons support a label; they never replace it except in the collapsed nav, where each icon has a
tooltip and an accessible name. No coloured icons.

## 10. Accessibility (WCAG 2.2 AA)

- Contrast: text ≥ 4.5:1, graphics and control edges ≥ 3:1, enforced on the tokens by `just check-frontend` and
  on rendered pages by axe in Playwright.
- Focus: always visible, a `focus.ring` `accent` outline at `focus.offset`; never removed. Focus order follows visual order.
- Targets ≥ `density.control.sm` (24px).
- Every chart has a text summary; every glyph has an accessible name; live alarm arrivals are announced through
  one polite `aria-live` region (assertive only for priority 1).
- No information by colour alone (section 2), and it holds in greyscale.

## 11. What not to do

- No hex, rgb, named-colour, px, rem, ms, z-index or inline style literals in components (the checker blocks them).
- No green "OK" states, no red/green toggles, no coloured backgrounds for state.
- No new font, icon set, colour or shadow without editing `design/tokens.json` and this file.
- No modal for anything an operator might need while an alarm arrives; use the side panel.
- No toasts for alarms; no auto-dismissing errors.
- No animations on live data; no flashing.
- Do not copy another product's brand: no logos, names, illustrations or exact assets.

## Sources

- Linear, [How we redesigned the Linear UI (part II)](https://linear.app/blog/how-we-redesigned-the-linear-ui):
  LCH colour, themes from a few variables, Inter Display for headings, density and alignment of navigation.
- Linear, [Behind the latest design refresh](https://linear.app/blog/behind-the-latest-design-refresh): chrome
  recedes, "structure should be felt not seen", warmer less saturated greys, fewer borders, smaller icons.
- Linear, [A design reset (part I)](https://linear.app/blog/a-design-reset): redesign as paying design debt in
  one sweep, starting from a concept.
- Linear changelog: [new command menu](https://linear.app/changelog/2019-12-18-new-command-menu),
  [keyboard shortcuts help](https://linear.app/changelog/2021-03-25-keyboard-shortcuts-help).
- ISA, [The high-performance HMI](https://www.isa.org/web/acom/article/the-high-performance-hmi): colour sparingly,
  redundant shape/colour/text alarm indicators, normal ranges, embedded trends, the four display levels.
- Control.com, [Going gray](https://control.com/technical-articles/going-gray/): grayscale graphics, colour only
  for abnormal, a style guide before the first display.
- Inductive Automation, [High-performance HMI techniques](https://docs.inductiveautomation.com/docs/2027/ignition-modules/vision/common-tasks-in-vision/high-performance-hmitechniques.md):
  priority 1 red rectangle, priority 2 yellow triangle, indicators next to equipment, avoid red/green pairs.
- W3C, [WCAG 2.2](https://www.w3.org/TR/WCAG22/): 1.4.1 use of colour, 1.4.3 and 1.4.11 contrast, 2.5.8 target size.
