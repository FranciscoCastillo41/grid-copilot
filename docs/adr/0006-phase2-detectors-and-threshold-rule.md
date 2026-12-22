# 0006 · Phase 2 detectors, shared scoring pipeline and validation-only threshold rule

**Status:** Accepted (2026-12-19)

**Context:** Phase 2 needs a detector that scores every second of HAI 21.03 for anomaly, with baselines
first (z-score, PCA, Isolation Forest) and a small primary model trained from scratch. HAI's train files are
normal operation only; attacks are labelled only in the test files. The standard forbids using test data for
thresholds, early stopping or model selection, so the operating point must be chosen without any labelled
attack. Operators lose trust fast, so the false-alarm rate matters more than a few seconds of latency.

**Decision:**

1. **One pipeline, four detectors.** Every detector implements `fit(fit, val)` / `score(segment)` on data
   normalised with fit-data statistics; smoothing, thresholding and metrics are shared, so differences in
   results come from the detector alone.
2. **Primary model: causal dilated 1D-CNN forecaster.** Input: last 60 s of all varying tags; output: every
   tag at t+1, as last value + learned correction. 5 layers (dilation 1–16, kernel 3, 64 channels),
   64,121 parameters. Score = the worst tag's forecast error divided by that tag's error spread on validation.
   Trained with Adam/MSE on every 10th window, early stopping on validation loss (patience 3).
3. **Splits by time.** Validation = the last 15% of train rows by time (the tail of `train3`, 1.6 days).
   Fitting sees only rows earlier than every validation row.
4. **Threshold rule (stable).** Scores are smoothed by a trailing 10 s mean (causal). The threshold is the
   lowest validation score t such that t **and every higher candidate** give at most 1 alarm event per day
   on validation. The event count is not monotone in t (raising t can split one event into several), so
   "the lowest passing t" can sit on an island just below failing values; for PCA on 21.03 that island was
   18.6 while values up to 23.8 still failed. The rule is computed exactly in O(n log n)
   (`scoring.events_at_candidates`) and frozen before the test splits are read (`train.run` loads test
   splits only after the threshold exists; a test asserts the order).
5. **z-score baseline** = per-tag z against fit-data mean/std, max over tags, then the shared trailing
   10 s mean. The standard's "rolling" is read as the causal smoothing; a z-score against a trailing
   mean/std would adapt to a slow attack and hide it.
6. **Constant tags are dropped** (22 of 79 in 21.03) and listed in each `run.json`.
7. **Dependencies:** `torch` (the standard's training framework; no from-scratch autograd), `scikit-learn`
   (PCA, Isolation Forest, AUROC/AUPRC; re-implementing these would be untested duplication), `polars`
   (Parquet, per the Python rule), `pydantic` + `pyyaml` (config standard), `typer` (CLI rule), `numpy`.
   MLflow is **not** added yet: each run writes `run.json` with config, git SHA, manifest hashes, seed and
   library versions, which covers the tracking standard's content without a server.

**Results** (HAI 21.03, test1–5, 50 attack events, 4.55 normal days; provisional metrics from
`model/src/grid_model/metrics.py`, no CIs yet). All four runs are from commit `53d7759`, seed 7, run ids
under `artifacts/runs/` (gitignored; `run.json` holds manifests, config hash, threshold and versions).
The CNN run records `git_dirty: true` because `docs/STATUS.md` was being edited while it ran; no code
differed, and its metrics are bit-identical to two earlier runs. (2026-12-22: that module is gone from later commits;
`evals` is the only code that scores detectors against labels. These numbers reproduce from `53d7759`.)

| Detector | Run id | Events caught | False alarms/day | Median TTD (s) | Point F1 | AUROC | AUPRC |
|---|---|---|---|---|---|---|---|
| z-score | `zscore-32aa7c3aa6ce-20261219T205311603919Z` | **39/50** | 1.32 | 29 | **0.482** | 0.830 | 0.533 |
| PCA | `pca-35d759a8d494-20261219T205317296360Z` | 37/50 | **0.44** | 33 | 0.478 | 0.910 | **0.626** |
| Isolation Forest | `iforest-5e288b19b95e-20261219T205326034506Z` | 13/50 | 2.86 | 67 | 0.078 | 0.788 | 0.235 |
| 1D-CNN | `cnn-7575ac9361b3-20261219T205336847247Z` | 31/50 | 4.40 | **21** | 0.250 | **0.915** | 0.541 |

"False alarms/day" counts every alarm event that overlaps no labelled attack, including alarms that start
just after an attack ends (smoothing lag, process recovery). Phase 3 defines the final rule (eTaPR has an
ambiguous region for this).

The CNN ranks seconds best (AUROC) but, at the frozen operating point, raises 10× PCA's false alarms and
catches fewer events. PCA catches 2 fewer events than z-score at a third of its false alarms. **PCA is the
current champion; the CNN does not yet justify itself.** These numbers
were seen once and must not be used to tune the CNN (that would be test-set peeking); the next change needs
a labelled validation set first (see Consequences).

**Alternatives considered:**
- *Leave-one-out regressor (predict each tag from the other tags at the same second):* closest to "predict
  each sensor from the others", but needs one forward pass per tag per second (57× inference cost) and
  ignores dynamics. Worth trying as a second primary model once evals exist.
- *GRU/LSTM forecaster (HAICon 2021 style):* strong on HAI, but slower on CPU and harder to export and
  match in Rust (`serve/infer`); the CNN is plain convolutions.
- *Threshold at a fixed validation quantile (e.g. 99.9th):* simpler, but a quantile says nothing about
  alarm events, which is what operators count.
- *Pick the threshold to maximise F1 on a test file:* gives better-looking numbers and is test leakage.

**Consequences:**
- Validation holds no attacks, so the threshold controls false alarms but cannot trade them against
  recall. Phase 3 should decide (ADR) whether to hold out one labelled file as a validation set; doing so
  shrinks the reported test set.
- False alarms on test (0.44–4.4/day) exceed the 1/day target for three detectors: validation (the tail of
  one train file) under-represents normal variation in other periods. A longer or more varied validation
  window, or per-tag error scales that are robust to drift, are the first things to try, judged on validation.
- Dropped constant tags make attacks that only flip a switch invisible; a rule-based "constant tag changed"
  check is cheap and belongs in Phase 4 alerting.

**Verification:** `just check-model` (124 tests: manifest refusal, time-split and causal-smoothing
properties, threshold rule vs brute force, hand-worked metrics, train-before-test load order, same-seed CNN
determinism, exact threshold sweep vs brute force). Reproducibility tolerance: **zero**. Three real-data
CNN runs with seed 7 (same machine, torch 2.x CPU, `threads: 4`) gave byte-identical `metrics.json` and
`test_scores.parquet`. Across machines (e.g. Apple Silicon) float results may differ; that tolerance is
to be measured on the Mac run. Revisit when Phase 3 reports
eTaPR with CIs: if PCA and CNN CIs overlap, keep PCA.
