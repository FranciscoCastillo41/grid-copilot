# 0012 · Per-site recalibration study on HAI 23.05 (a follow-up, not the exam)

**Status:** Accepted (2026-12-20). First committed as 0011 (`5f2c73f`), renumbered to 0012 because the Phase 4 alert-service ADR took 0011.

Written and committed before any recalibration result was computed, and before any 23.05 score was looked at
beyond the exam report. The git history of this file is the proof.

**Context:** The ADR 0009 final exam is spent. The frozen PCA rule (0.79 × its 23.05 train-tail anchor) scored
eTaPR F1 0.221 [0.104, 0.341], 13/52 attacks, 2.22 false alarms/day on 23.05 `hai-test1` + `hai-test2`, against
0.743 on held-out 21.03 (run `hai-23.05-exam-20261219T230608Z`). Every candidate dropped the same way. The
anchor-relative alarm line was the only parameter carried over from 21.03 and not re-fit, so it is the first
suspect, but a weak score (exam AUROC 0.64–0.77, against 0.96 for the CNN on 21.03) would also explain it. Phase 4
needs to know which: if per-site calibration recovers performance, the alert service ships a per-site parameter
file; if not, the detectors themselves need work. Real sites have few labelled attacks, so the question is also
how many labels calibration needs.

**Decision:**

1. **The exam result is untouched.** This study writes only `evals/results/hai-23.05-recal.{json,md}`,
   `evals/sites/*.json`, its own run directory, and a fenced block (`<!-- recal:start -->` … `<!-- recal:end -->`)
   appended to `docs/phase3-scorecard.md` below the exam row. It refuses a plan name that belongs to an exam. It
   never reads or writes the exam lock or the exam report, and
   it is labelled "23.05 recalibrated (not the exam)" everywhere it appears. The ADR 0009 exam numbers remain the
   headline of Phase 3.
2. **Same detectors, retrained exactly as the exam did.** 23.05 train1–4, the 21.03 hyperparameters and seed, the
   anchor recomputed on the 23.05 train tail. Only alarm-rule parameters are re-chosen. The smoother and the
   detectors are not re-fit (deferred: it needs raw scores, and the alarm line is the declared suspect).
3. **Two folds, by whole file.** Fold A calibrates on `hai-test1` and evaluates on `hai-test2`; fold B the
   reverse. A file's labels are never read by the fold that evaluates on it. Files are scored from a cold start,
   so windows never cross a file; the run checks the gap between the files is at least the 70 s ADR 0009 purge
   (window 60 s + smoothing 10 s) and records it. The headline is **cross-fitted**: both evaluation files pooled
   (all 52 events), each scored by the rule its partner file chose.
4. **Label budget (learning curve).** For `n` in {1, 2, 3, 5, 8, 12, all}, calibration sees the *first n attacks
   in time* of its file: the file is cut at the midpoint of the normal time between attack n and attack n+1
   (the ADR 0009 bootstrap cut), and only the prefix is used. This is what a site has after its first n labelled
   incidents. Budgets above a file's event count are skipped. Label-free and label-light points at **n = 0**:
   - *exam rule*: the frozen 21.03 multipliers (reproduces the exam on each evaluation file);
   - *site anchor*: `k = 1`, i.e. each detector's own 1-false-alarm/day line on the 23.05 train tail;
   - *false-alarm feedback*: the frozen rule with its main multiplier (`k`, or `k_tripwire` for cascade and AND)
     lowered or raised to the lowest grid value whose ±1-step neighbours all keep ≤ 1 false alarm/day on the train
     tail plus the calibration file's normal time. It needs no attack labels, only to know which alarms were
     false, which a site learns from operators dismissing them.
5. **Choice rule at n ≥ 1:** ADR 0009 item 5 unchanged (maximise eTaPR F1 subject to ≤ 1 false alarm/day on the
   train tail plus the prefix's normal time, knife-edge guard over ±1 grid step, ties to fewer false alarms then
   larger `k`), for every candidate: PCA, CNN, z-score, Isolation Forest, cascade, AND, blend. **Grid widened** to
   `k` in [0.25, 8.0], 96 log-spaced values (the 21.03 grid's lower edge bound two 21.03 choices); blend weights
   as ADR 0009. To keep the run near the validation run's cost (2 folds × 7 budgets), cascade and AND keep their
   frozen window and re-choose both multipliers on a 32 × 32 grid over the same range.
6. **Headline and ceiling.** Pre-declared headline: **PCA, n = all, cross-fitted**. Others are reported beside
   it, not chosen from. An **in-sample ceiling** (calibrate and evaluate on the same file, all labels) is reported
   as a diagnostic upper bound, never as a result: if even the ceiling is low, the score is the problem, not the
   line.
7. **Uncertainty:** ADR 0009 item 4 unchanged (event-block bootstrap, 2000 resamples, seed 7) on every evaluation
   number. With one fold per direction and first-n prefixes, small-n points are single draws; the report says so.
8. **Shift diagnosis** (after scoring, reported, never used to choose anything):
   - tag schema: 23.05 tags against the 21.03 tags in the validation run record (added, removed, constant);
   - drift inside 23.05: false alarms/day of each detector at `k = 1` on test normal time, against 1.0 by
     construction on the train tail; the tags with the largest mean shift (in train-fit standard deviations)
     between the train tail and test normal time;
   - attack mix: per event, duration, caught or missed by the headline rule, and the process of its most
     deviating tag (*inferred*, since 23.05 labels carry no per-process columns);
   - per-detector AUROC per file and the in-sample ceiling.
9. **Per-site parameters for Phase 4.** Each fold at n = all writes `evals/sites/<site_id>.json`: the exact
   `frozen.json` schema (same `choices`, `champion`, so one parser reads both) plus `site_id`, the 23.05 anchors,
   `base_params_sha256` (the 21.03 frozen hash it replaces) and the calibration provenance (file, events used,
   run id). Site ids are `hai-23.05-test1` and `hai-23.05-test2` (the file it was calibrated on). The champion
   stays PCA.
10. **One command on the Mac:** `just eval-recal`. It needs 23.05 already ingested, as `just final-exam` left it
    (the HAI GitHub LFS fetch is over quota, so the data comes from the Kaggle mirror by hand), and refuses a dirty
    tree so the recorded git SHA is the code that ran.

**Alternatives considered:**
- *Recalibrate on both exam files and report that:* in-sample; it is kept only as the ceiling in item 6.
- *Split each file by time into calibration and evaluation halves:* more events per side but seconds minutes
  apart in one recording, and the first half would always calibrate the second; whole files in both directions
  are cleaner and use every event for evaluation.
- *Random n-event subsets with many repeats:* smoother curves, but a site never gets a random subset of its
  attacks; it gets the first ones. Time-ordered prefixes match deployment.
- *Re-fit the smoother window or retrain detectors per site:* deferred; one change at a time tells us whether
  the line alone is the fault.

**Consequences:** Each fold is one draw, so small-n numbers are noisy and are reported as such. The FA-feedback
point assumes operator dismissals are reliable labels of normal time. The cross-fitted headline uses both exam
files, so no clean 23.05 test data remains after this study; any further 23.05 tuning is in-sample. Phase 4 gets a
site file it can load with the same parser as `frozen.json`.

**Verification:** `evals` tests on synthetic data assert that a fold never reads its evaluation file's labels
before its rule is chosen, that the prefix at budget n holds exactly n events and none of the next, that the study
neither reads nor writes the exam lock or report, that n = 0 *exam rule* reproduces the frozen rule's alarms, and
that each site file validates as `Frozen`. The report lists the run id, git SHA and the gap between the two files.

**Amendments** (none changes a choice, a rule or a result; each is listed so the record stays honest):
- *2026-12-22, alarms that never end.* The false-alarm count of items 4 and 5 counts alarms that touch no attack. An
  alarm that is always on touches every attack, so it counts as none. The "false-alarm feedback" rule takes the lowest
  line within that budget, so for Isolation Forest it took the lowest on the grid (0.25 × anchor), which is always in
  alarm: 52/52 caught at 0.00 false alarms a day, for 100% of normal time in alarm and an eTaPR F1 of 0.000. PCA, the
  headline, is not affected (0.1% of normal time at the same point). A site using this feedback rule must also cap the
  time in alarm.
- *2026-12-22, a line that cannot be reached.* An Isolation Forest score cannot exceed 1. Its frozen line (4.0 × an
  anchor of 0.610) and every line chosen with labels (n ≥ 1, 8.0 ×) are above that, so their 0/52 comes from the
  tie-break to the larger `k`, not from the detector.
