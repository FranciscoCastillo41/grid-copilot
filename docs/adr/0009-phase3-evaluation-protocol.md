# 0009 · Phase 3 evaluation protocol: labelled validation split, selection rules, one final exam

**Status:** Accepted (2026-12-19)

Written and committed before any Phase 3 result was computed. The git history of this file is the proof:
every later commit that adds a result must come after it.

**Context:** ADR 0006 froze thresholds on attack-free data, so they control false alarms but cannot trade them
against recall. ADR 0007 plans a hybrid (PCA tripwire, 1D-CNN confirm) whose rules, windows and weights must be
chosen on labelled data. The only labelled data in HAI 21.03 are the five test files, and Phase 2 already
scored all five once, in aggregate, at fixed thresholds (no choice was made from them). A clean final number
therefore has to come from data nothing has touched: HAI **23.05**, recorded two years later with different
attacks (52 events in `hai-test1`/`hai-test2`). Labels in 21.03 test files (label columns only, no scores) give
these facts, which the split below uses:

| File | Time (UTC) | Events | Processes (per event) | Normal hours |
|---|---|---|---|---|
| test1 | 07-07 06:00 → 18:00 | 5 | 1 1 1 2 2 | 11.8 |
| test2 | 07-09 06:00 → 07-10 15:00 | 20 | 2 1 1 1 1 1 2 1 1 1 2 2 1 1 2 1 2 1 3 3 | 32.0 |
| test3 | 07-12 15:00 → 07-13 21:00 | 8 | 1 1 1 2 2 12 12 12 | 29.6 |
| test4 | 07-28 03:00 → 14:00 | 5 | 1 13 13 12 23 | 10.7 |
| test5 | 07-30 01:50 → 07-31 03:30 | 12 | 12 12 12 13 12 23 2 1 1 1 23 1 | 25.1 |

**Decision:**

1. **Three piles, by whole files.**
   - *Labelled validation* ("quiz"): 21.03 **test2 + test4**: 25 events, 42.7 normal hours, every process
     (P1, P2, P3) and every multi-process combination in 21.03 (12, 13, 23). Every choice below is made here.
   - *Held-out 21.03*: **test1 + test3 + test5**: 25 events, 66.5 normal hours. Read only after every choice is
     frozen, and used for exactly one decision (item 6). Reported as "seen in aggregate in Phase 2, never tuned on".
   - *Final exam*: HAI 23.05 `hai-test1` + `hai-test2`. Opened once, after everything is frozen (item 7).
   - Train data is unchanged from ADR 0006: 21.03 train1–3, the last 15% by time is the attack-free *train tail*.
2. **Purge gaps.** Windows never cross a file (every file is scored from a cold start), so the minimum purge is
   one model window plus smoothing: 60 + 10 = 70 s. The measured gaps between any validation file and any
   held-out file are at least 35 h (test1→test2 36 h, test2→test3 48 h, test4→test5 36 h). Inside train data,
   fit and train tail are separated by `purge_s` = the CNN window (60 s) using the shared `time_holdout`.
   Calendar order is not a guard here: 21.03 test3 overlaps train1 in time and test2's last second equals train1's
   first, so files are separate recordings; the guard is "never used to choose", enforced in code.
3. **Metrics.** Headline: **eTaPR F1** (Hwang et al., SAC '22), θp = 0.5, θr = 0.1, δ = 0 (the reference
   implementation's defaults), computed on all files of a pile with a forced break between files. Also reported:
   events caught (any alarm second inside the event), **false alarms/day** = alarm events overlapping no attack
   (strict: an alarm that starts right after an attack ends counts as false; post-attack alarms are counted
   separately so the strict number can be read), **time to detect** (seconds from event start to the first alarm,
   median and p90 over caught events), point P/R/F1 (reference only), AUROC/AUPRC of the raw score, and per-process
   event recall (P1, P2, P3, multi). Point-adjusted F1 is not reported.
4. **Uncertainty.** 95% percentile bootstrap, 2000 resamples, seed 7, over **events**: each file is cut into one
   block per event, at the midpoints of the normal time between consecutive events; a block carries its event,
   its normal time and its alarms (an alarm crossing a cut is split). Paired comparisons resample the same blocks
   for both detectors. Overlapping CIs are reported as "no clear difference".
5. **Thresholds are relative to a label-free anchor.** For each detector the *anchor* is ADR 0006's stable
   1-false-alarm-per-day threshold on the train tail. Every alarm line is `k × anchor`. Only the multipliers `k`,
   windows and blend weight are chosen on the labelled validation pile, so the recipe transfers to a new dataset
   version without labels: retrain, recompute the anchor on its train tail, apply the frozen `k`.
   - *Rule:* maximise validation eTaPR F1 subject to **≤ 1 false alarm/day** on all attack-free validation time
     (train tail + normal time of the validation files). *Knife-edge guard:* a candidate's F1 is the worst F1
     over its neighbours within ±5% in `k`, and the budget must hold at every neighbour; ties go to the larger `k`.
   - *Grid:* `k` from 0.5 to 4.0, 64 log-spaced values; coincidence window W ∈ {0, 30, 60, 120} s; blend weight
     w ∈ {0, 0.1, …, 1}.
6. **Candidates and champion.** PCA alone, CNN alone (z-score and Isolation Forest as baselines), and the ADR 0007
   hybrids: **cascade** (PCA alarm, shown once the CNN exceeds its own line within W s before or during the PCA
   alarm), **AND** (each detector's alarm held W s, alarm when both hold), **blend** (`w·z(log PCA) + (1−w)·z(log CNN)`,
   standardised on the train tail). Each candidate gets its best parameters by the rule above. The best fusion
   on validation goes against PCA on held-out 21.03 with ADR 0007's rule: it becomes champion only if its eTaPR
   F1 CI does not overlap PCA's, or its F1 CI overlaps and its false alarms/day are lower. The champion is written
   to `frozen.json` before the exam.
7. **Final exam, once.** One command on the Mac ingests 23.05, retrains every detector on 23.05 train1–4 with the
   same configs and seed, recomputes anchors on the 23.05 train tail, applies the frozen parameters, then reads the
   exam labels and writes the report. It refuses to run if `frozen.json` is missing or its hash differs from the
   one in the scorecard, and it refuses a second run once exam labels have been read (a lock file records when).
   The scorecard headline is the pre-declared champion; the other candidates are reported beside it, not chosen
   from.

**Alternatives considered:**
- *Hold out labelled events at random:* nearby seconds and same-day process state would sit on both sides.
- *Split 21.03 test files by time inside each file:* gives more files on each side but puts quiz and held-out
  seconds minutes apart in one recording; whole files are cleaner and the 35 h gaps make the purge trivial.
- *Use all five 21.03 test files as validation and only the exam as test:* more labelled events for tuning, but
  no in-version check before the exam and no data to pick the champion without touching the exam.
- *Absolute thresholds frozen on 21.03 scores:* cannot transfer to 23.05, where detectors are retrained and score
  scales differ; re-choosing them on 23.05 would need 23.05 labels, which would spend the exam.

**Consequences:** Validation has 25 events, so fusion parameters are chosen on few events; the grid is small and
the knife-edge guard trades a little validation F1 for stability. Held-out 21.03 numbers are not clean (Phase 2
saw them in aggregate) and are labelled so. 23.05 has 86 tags against 79, different attacks and label files
without per-process columns, so per-process recall on the exam is reported only if its labels carry it. If the
exam command fails before exam labels are read (e.g. an ingest format surprise), it can be fixed and re-run; after
labels are read, any change makes the exam spent and the result is reported as such.

**Verification:** `evals` tests assert the order (no held-out or exam labels are read before `frozen.json` is
written), that every frozen parameter comes from validation files only, the eTaPR implementation against outputs of
the reference implementation (saurf4ng/eTaPR, commit `af9e7ae`), and bootstrap/false-alarm/TTD on hand-worked
cases. The scorecard lists the run ids of the validation run, the held-out run and the exam run.

**Amendments after the validation run** (none changes a frozen choice; each is listed so the record stays honest):
- *Blend line:* `k × anchor` is applied on the exponential scale of the blend, i.e. the line is `anchor + ln k`
  (the blend is a z-score, which can be negative). This was how the code ran from the first run.
- *Tie-break:* the code breaks ties on guarded F1 by fewer false alarms/day first, then larger `k`.
- *Exam guards added after review:* the exam refuses unless the frozen parameters hash to the value recorded in
  the validation report (`45030e1a…`), refuses if any detector's hyperparameters differ from the 21.03 configs,
  writes its lock into `evals/results/` (committed) as well as `artifacts/`, and treats null labels as an error.
- *Bootstrap:* attack-free tracks are resampled as event-less blocks (none exist in 21.03, so 21.03 numbers are
  unchanged).
- *eTaPR verification:* running the downloaded reference code was blocked in the cloud session. The test oracle is a
  line-by-line port of the reference (`evals/tests/reference_etapr.py`, 300 random cases incl. δ > 0, plus
  hand-worked cases). `evals/tests/golden/make_etapr_golden.py` generates goldens from the real reference; the test
  that reads them is skipped until that file is committed.
- *Grid edge:* the cascade's CNN confirm line (0.5 × anchor) and the blend's line (ln 0.5) sit on the lower edge of
  the k grid. The grid was not widened: held-out had already been read in the same run.
- *Provenance:* `ingest/` was committed while the validation run was in progress, so the detector records in
  `evals/results/hai-21.03-validation.json` show a later SHA with a dirty flag; `model/` and `evals/` code was
  identical to `e0e5833`. Runs now record one git state per run.
