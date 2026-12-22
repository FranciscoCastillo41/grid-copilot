# Operator dashboard: UX spec

What each screen is for, mapped to what an operator does when an alarm sounds. How it looks is `DESIGN.md`; how it is
built is `docs/standards/07-dashboard.md`. This file says **which screen answers which question, in how many
keystrokes, and what happens when something is broken**.

## 1. The job

The operator's loop, from the project's control-room research (2026-12-21; the figures come from secondary summaries
and published studies, because the ISA and EEMUA standards themselves are paywalled):

| Fact | What it means here |
|---|---|
| About 49 s per alarm, and diagnosis, not detection, is the slow part | The answer to "what, where, how bad, seen before?" is on one screen, with no navigation |
| Peaks of 31 to 100+ alarms in 10 minutes | No pop-ups, no sounds of our own, no toasts for alarms. Bursts are grouped |
| Operators distrust black boxes and tools that cried wolf | Every claim shows its evidence; "unknown" is a normal answer; verdicts are one key |
| "This looks like what happened on *date*" is the explanation they value most | Similar past incidents, with dates and their verdicts, sit beside the explanation |
| Handover at shift change loses information | A handover view builds itself from the log; the operator edits, never starts blank |
| Suspected cyberattacks belong to the OT security team | The console says "escalate", gathers the evidence, and never makes the reporting decision |
| In the 2003 blackout the alarm system failed silently | Lost stream, stopped data and a failed API each show at once, in words |

## 2. The loop, screen by screen

| Step | Question in the operator's head | Where | Keys | Target |
|---|---|---|---|---|
| **1 Alarm** | Is something new? How urgent? | **Alarm feed**, always on the left of the console. New first, then acknowledged, then cleared; inside each, priority then newest | none | Visible ≤ 1 s after the API emits it |
| **2 Acknowledge** | Tell everyone I have it | Same row, or the incident header | `A` (then `N` for the next new one) | 1 key, on screen in ≤ 100 ms |
| **3 Diagnose** | What happened, where, is it real, have we seen it? | **Incident** (centre): what does not add up, one-sentence summary, the tags involved against their bands, trend. **Copilot** (right): likely cause and confidence, evidence, similar past incidents | `J` `K` move, `E` copilot, `L` trend | Read in ≤ 15 s without scrolling at 1440 × 900 |
| **4 Act** | What do I check, whom do I call? | **Checks** in the copilot panel, with a message ready to read out to the field operator. For a suspected attack, an evidence pack for OT security | `C` field message, `S` OT security pack | 1 key to a finished message |
| **5 Log** | Write it down | **Verdict** and **Resolve**, with the log entry already drafted from the facts; the operator edits it and it is stored in the append-only incident log | `V`, `R` | ≤ 10 s |
| **6 Hand over** | What does the next shift need to know? | **Handover**: still in alarm, waiting to be resolved, suspected cyber, data problems, what was closed | `G` `H` | One page, copied or printed |

The overview (`G` `O`) is the step before the loop: which plant needs me, and is its data arriving?

## 3. Screens

### 3.1 Console (`/`, default)

```
┌ nav ───┬ alarm feed ───────────┬ incident ────────────────────────┬ copilot ──────────────┐
│ Alarms │ New 2                 │ [1] HIGH  P1_FT03 …     A  V  R  │ Likely sensor fault   │
│ Overv… │ ▌[1] P1_FT03 Return…  │ What happened (one sentence)     │ medium confidence     │
│ Hand…  │ ▌[2] P2_VT01 Turbi…   │ Where: tag  value  ▁▁█▁  +7.5 σ  │ Evidence              │
│        │ Acknowledged 1        │ Trend: score against its line    │ Seen before: 14 Dec … │
│ plants │  [1] P1_LIT01 …       │ History                          │ Checks 1 2 3          │
│ name   │ Cleared 3             │                                  │ [C] field  [S] OT sec │
└────────┴───────────────────────┴──────────────────────────────────┴───────────────────────┘
```

- The URL holds the selected incident and the filter, so a link or a reload lands on the same screen.
- Selecting is opening: `J`/`K` moves the selection and the incident follows at once. There is no separate "open"
  step to wait for. `Enter` moves keyboard focus into the incident; `Esc` comes back.
- The feed is never covered. Verdict and resolve open as popovers on their button, not as modals, and the popup stays clear of the feed.
- **Copilot not there yet:** the panel says "Explanation pending" and the rest works. The console never waits for it.
- **Cause unknown** is shown as plainly as any other answer, with what data would settle it.

**Sidebar.** Always there, foldable with `[`, quieter than everything else:

| Part | Contents | Arrives in |
|---|---|---|
| Top | Search (`⌘K`), overview of every plant (`G` `O`) | 1 |
| Alarm views | Active, New, Acknowledged, Cleared, each with its count | 1 |
| | Resolved | 2 |
| Plants | Each plant with its worst alarm, its count, and STALE if its data stopped; click to see only that plant | 1 |
| Work | Shift handover (`G` `H`) | 5 |
| Bottom | Shortcuts, fold, who is on shift | 1 |

Folded, the icons keep their alarm marks. Narrowing the feed never hides a new alarm silently: it says how many are
outside the view.

### 3.2 Bursts

A burst is more than 10 alarms opened within 10 minutes (the usual alarm-flood definition). Then, and only then:

- alarms from the same plant and process that opened within 10 minutes of the one before become one group row, with a
  count per priority and how many are new;
- the feed header says "Burst: 14 alarms in 10 min, grouped";
- a group takes the highest priority inside it, so a HIGH is never buried under a LOW.

There is **no "acknowledge all"**. Acknowledging says "a person has seen this"; a bulk key would make that untrue
exactly when it matters. `Enter` opens a group and `A` `N` walks through it.

### 3.3 Handover (`/?handover=8h`)

Built from the incident log for the last 8 or 12 hours of each plant's own clock. Sections in the order the next
shift needs them: data problems, still in alarm, cleared but not resolved, suspected cyber, resolved. The API
says when an alarm ended, not when it was resolved, so the last list goes by its end. The
outgoing operator adds notes and ticks a short checklist, then copies or prints it. The alert API has no place to
store a handover, so the page says plainly that the notes stay in this browser tab until copied or printed.

### 3.4 Overview (no incident selected)

One line per plant: alarms by priority, data freshness, alarm line, and whether anything is in alarm. No actions.

## 4. Speed

- Every action has a key, and every key has a palette entry (`⌘K`) and a line in the `?` sheet.
- Acknowledge, verdict and resolve show their result at once and roll back, with the server's reason, if refused.
- Neighbouring incidents are fetched ahead, so `J`/`K` does not show a loading state in normal use.
- Live data never animates.

## 5. When things break

| What broke | What the operator sees |
|---|---|
| Live stream dropped | Banner across the feed: STALE, since when, "Retrying in 5 s". Rows stay, marked as not live |
| API unreachable | The same banner, plus an error with the request id in any panel that has nothing to show |
| One plant's data stopped | STALE against that plant in the nav and in its incidents; other plants unaffected |
| A replay finished | "Data ended", in words, not as a fault |
| Copilot slow, down or unsure | "Explanation pending", "no checked answer; raw alarm shown", or "Cause unknown". Never blank |
| One panel crashes | That panel shows what failed and Retry. The feed keeps running |
| Acknowledge refused | The row goes back to NEW and a notice stays until dismissed |

## 6. Time

Rows show how long ago an alarm opened **by its plant's clock** (the time of that plant's latest frame), not the
browser's, so a replay of 2020 data reads "2 min ago" and a wrong PC clock cannot make an alarm look old. Operator
actions are stamped by the server in wall-clock time and shown as such.

## 7. What the API cannot do yet

| Gap | Now | Next |
|---|---|---|
| Tag history covers only the hours since the service started, 4 h by default (ADR 0024) | Draw what `oldest_ts_ms` allows and say where it starts; a gap stays a gap | A historian connection, only if operators ask |
| A plant's service may not know its time zone (`time_zone` null) | Its times are in this console's zone, and say so | Set `time_zone` in that plant's config |
| No place to store a handover | Copy or print | Only if it proves useful |
| No message delivery to the field or OT security | Prepare the text; a person sends it | Out of scope: the console is advisory |

## 8. Build order

1. Dashboard skeleton with every gate on, the console shell, the alarm feed, keyboard map and palette.
2. Incident, copilot, similar incidents, acknowledge, verdict, resolve, field message and OT security pack.
3. History window in the alert service (contract 1.2, ADR).
4. Live trends, tag view and plant mimic.
5. Handover, overview, end-to-end and performance tests against the real service, screenshots and recording.
