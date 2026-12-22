# 0023 · A public replay of recorded attacks, with no server

**Status:** Accepted (2026-12-21), recorded again with the control checks on 2026-12-22 (ADR 0030)

**Context:** The dashboard needs feedback from people who work with plants, and nobody outside the project will clone a
repository and start four services to give it. They need a link. The console only makes sense with alarms in it, the
sample alarms are made up, and the copilot has not run with a real model yet. Francisco approved a public replay on
2026-12-21.

**Decision:**
1. **Recorded, not simulated.** `just record-replay` plays the five HAI 21.03 test files through the real alert service
   as one plant and stores what its API returned: 49 alarms with their events. `dashboard/replay/recording.json`
   (1.6 MB) is committed, credited and shared under CC BY-SA 4.0 (`dashboard/replay/NOTICE.md`).
2. **What plays:** the 12 labelled attacks of test5, the last file, from 20 s before each attack until its alarm has
   cleared. The hours between are skipped and the page says so. An attack the detector missed would play like the rest; the control checks miss none of these.
   Alarms from test1 to test4 are the history, with the labels as their verdict.
3. **The truth is on screen.** Time stops at the end of each attack so its outcome can be read. A bar above the console says that this is a recording, what the attackers changed (from
   the dataset manual, whose start times and durations match the labels to the second) and how long the detector took.
   It also says throughout that the detector was built with these attacks in view, and at the end gives its result on
   attacks it had not seen (34 of 52 on HAI 23.05, ADR 0029).
4. **No answer looks like a model's.** The explanations are prepared examples. They go through the copilot's own tools
   and grounding check, their `generator` reads "example text, no model", and the page says the same in words.
5. **Static files only.** The console is the same code; only two labels know they are in a replay
   ("Recording" for "Live", and the testbed's time zone). `dashboard/replay/` answers its requests inside the page with the
   in-memory service the tests already use. No server, no account, no service worker, nothing sent. The visitor's
   name and display choices stay in their browser, as in the console.
6. **Hosting:** GitHub Pages, from a workflow of its own that runs on `main` only and holds the one write permission it
   needs (`pages`, `id-token`). `ci.yml` stays read-only (ADR 0010).

**Alternatives considered:**
- *Host the real service:* costs money, needs care around the clock, and every visitor would share one alarm list.
- *A video:* nobody can click it, so it shows the look and not the workflow. One will come for the README.
- *The sample alarms:* invented data on a public page is what an engineer would spot first.
- *No explanations until a real run:* honest too, but it hides the pane most worth criticising. To be replaced by real
  model output, with the model's name, once that run exists.

**Consequences:** `mocks/service.ts` now folds events as the Go service does, for the tests and the replay alike; a unit
test replays all 49 recorded incidents through it and expects exactly what the service returned. The recording ages: a
new detector or contract version means recording again. The replay shows one testbed the detector was trained on, so it
says nothing about another plant.

**Verification:** `just check-dashboard` plays an attack as a visitor would, on a phone too, and checks that the page
asks for nothing but its own files.
