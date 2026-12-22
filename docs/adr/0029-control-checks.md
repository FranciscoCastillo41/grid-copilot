# 0029 · Control checks: one expected value per control relationship

**Status:** Accepted, pre-registered (2026-12-22). Written and committed before any HAI 23.05 test file was opened in
this work. The git history of this file is the proof: every commit that adds a result comes after it.

**Amended before any result (2026-12-22).** A code review of the first version (`0aa275e`) found that expected values were
held inside the training range even when the reading itself left it, so a normal day slightly hotter than any training day
would alarm. Leaving training days out showed up to 17 false alarms a day from this. An expected value may now follow the
reading beyond that range. The review also corrected one entry of the attack list and made the exam save its alarms
before it opens a label. The line was then chosen again by the same rule.

**Result (2026-12-22), run once on HAI 23.05: all three goals met** (`evals/results/hai-checks.md`, run
`hai-checks-20261222T220253Z`; plan and line frozen in `6bd885a`, before the test files were downloaded in this work).

| | Caught | False alarms/day | Median delay | eTaPR F1 |
|---|---|---|---|---|
| Control checks | 34/52 | 0.63 [0.00, 1.69] | 8 s | 0.693 [0.587, 0.777] |
| PCA | 13/52 | 2.22 [0.88, 3.73] | 70 s | 0.221 [0.104, 0.341] |

- F1 difference +0.472, paired 95% interval [+0.344, +0.603].
- In all 34 catches the alarm named a loop that had been tampered with (always naming the pressure loop would score 14).
- **It is blind to part of the plant.** Of the 37 attacks that touch the pressure, flow or level loop it caught 34. Of the 15 that
  touch only the cooling, heating or turbine loops it caught none (PCA one). All three misses in the first group, and four in the
  second, change the controller's internal program.
- The false alarm rate rests on two alarms in 3.2 normal days, both just after an attack, so its interval reaches past the
  goal of 1.
- PCA's row equals its earlier exam (ADR 0009), which checks the scoring code.

The split by loop was made after the run, from the manual's list. The rest of this ADR stands as written before it.

**Context:** PCA is the champion, but it fell from 21/25 attacks on held-out 21.03 to 28/58 on 22.04 and 13/52 on 23.05. Six
detectors since have not beaten it. Plants are not monitored with one model of everything. Monitoring centres
[predict each reading from its causes, split by operating mode, and turn the pattern of misses into a named fault](https://www.power-eng.com/operations-maintenance/new-lean-m-d-solutions-promise-the-right-fix-at-the-right-time/),
and [EPRI's survey](https://restservice.epri.com/publicdownload/000000003002014148/0/Product) names too many false alarms as a common problem.
We follow that here with the control loops the HAI manual documents.

ADR 0028 tried loop models and lost to PCA. It predicted the *level* of each command. A controller's level depends on
everything it has added up since it started, which a 60 s window cannot see, so normal errors were large. How far the
command *moves* in 10 s is almost a fixed formula of setpoint and reading: in a first look at 22.04 (fitted on train1–4, measured
on train5–6), a straight line explains 99.8% of the movement of the pressure valve command and 97.4% of the level valve's.

**Decision:**

1. **Twenty checks** (`model/configs/checks.yaml`), each a ridge regression of one tag on its documented causes: nine
   on commands (does the command follow from setpoint and reading?), four on valve positions (is the valve where it was
   told to be?), five on the process (does the reading follow from what drives it?) and two on second copies of a reading.
   Inputs are read now and up to 60 s back. No check sees the past of its own target except the starting point of a change.
2. **A line per check.** The largest error it made on normal files its model was not fitted on, leaving out one training
   file at a time. Nothing is expected beyond the target's training range (a valve at its stop), unless the target itself went
   there; that range comes from all training files. An alarm needs an error, averaged over 3 s, above *line × that*. It stays on for *hold* seconds after.
3. **Operating mode** is an input, not a separate model: the setpoints, the demand from the grid simulator and the
   turbine's manual/automatic switch.
4. **The likely cause.** An alarm names the loop of its worst check over the first 10 s. Each check carries a sentence saying what does not add up.
5. **Data.** 21.03 and 22.04 are for development: the choice of checks was shaped by all their attacks. One line and one
   hold are chosen on both together: best mean eTaPR F1 among a small grid, at most 0.5 false alarms a day on each.
6. **Exam: HAI 23.05, once.** The checks are refitted on its normal days, with the frozen line and hold. *It is not a blind test
   for the project:* ADR 0009 and 0012 scored PCA and others on it, and its totals were known. It is unseen for this
   design: no 23.05 attack, label or test reading was used, only its training files, to match the seven setpoints it renames.
   While searching the manual, two lines describing 23.05-only attacks inside the controller (AE05, AE06) were seen. They changed nothing.
   23.05 does not record the temperature controller's output (`P1_B4005`), so 19 checks run there and the heating valve check
   works without that input. The plan lists every missing tag and the run refuses any other.
7. **What counts as good,** fixed now, on 23.05, and all three must hold:
   - at least **26 of 52** attacks caught (PCA 13; [LoopRes](https://www.researchsquare.com/article/rs-11601690/v1), the best published loop
     detector we found, reports 45.8%, about 24, with its line set on the test data);
   - at most **1 false alarm a day** (PCA 2.22);
   - a paired 95% interval for eTaPR F1 minus PCA entirely above zero.

   Naming is reported beside them, not a goal: the manual's list of 23.05 attacks is transcribed only after the run.
8. **HAI 20.07 stays unread.** Whatever the exam says, this is the last detector built here. Further ideas go to the roadmap.

**Development result** (tuned on these attacks, so it flatters the checks; `evals/results/hai-checks-develop.md`). The rule chose
2.5 × the largest normal error, held 30 s. On 22.04: 41 of 58 attacks, no false alarm, F1 0.721 (PCA 28, 1.98 a day, 0.499).
On 21.03: 49 of 50, 0.44 a day, F1 0.833 (PCA 37, 0.44, 0.652). A lower line catches up to 8 more but goes over the budget
on 21.03, and we keep the budget. All six false alarms 21.03 has at line 1.3 start within 2 minutes after an attack ends.

**Limits known now.** The turbine speed check is weak on 23.05: one training file sets its line, four times 22.04's, and with that
file left out it raised 36 alarms on it. The checks were tuned on 21.03 and 22.04, PCA's line on 21.03 only. These checks find numbers that contradict each other. An attack that forges a consistent story, or moves
an operator setpoint slowly and lets the loop follow, looks like normal operation (22.04's slow temperature setpoint attack is
missed). HAI's events are attacks, not equipment breakdowns. A sticking valve should trip the position checks, but no data here
tests that. The nearest public power plant data with labelled equipment faults we know of is
[Hill of Towie](https://zenodo.org/records/20204946) and [CARE to Compare](https://zenodo.org/records/15846963) (wind, ADR 0026 and 0027, both spent).

**Alternatives considered:**
- *Gradient-boosted trees for every check:* worse on the pressure, level and flow commands, where the formula is linear, and slower to
  serve.
- *A line per check tuned on attacks:* twenty numbers fitted to 108 attacks would not carry over.
- *Vote with PCA:* adds PCA's false alarms. On development data PCA catches 2 of 108 attacks that the checks miss.

**Consequences:** each site must list its loops, setpoints and valves, and keep the list current. When tags are renamed the
list must be updated, as 23.05 shows. The model is 20 small matrix products, so it can be served without ONNX; serving is
not part of this ADR.

**Verification:** unit tests on a simulated tank with a PI controller: a later row cannot change an earlier score; a moved
command is named within 5 s; a stuck valve is named as the valve; lines come from files left out of the fit; an input that never
moved in training is ignored; a reading beyond its training range is not an error by itself. The run test asserts the lock is on disk before any exam label is read.
