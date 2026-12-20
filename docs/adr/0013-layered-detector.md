# 0013 · Layered (defence-in-depth) detector, frozen on 21.03, final exam on HAI 22.04

**Status:** Accepted (2026-12-20)

Written and committed before any layered-detector result was computed. The git history of this file is the
proof: every commit that adds a layered result comes after it.

**Context:** The ADR 0009 exam is spent: on HAI 23.05 the frozen PCA rule caught 13 of 52 attacks at 2.22 false
alarms/day (eTaPR F1 0.221 [0.104, 0.341]; run `hai-23.05-exam-20261219T230608Z`) against 0.743 on held-out 21.03.
PCA has known blind spots: it scores one second at a time (no timing), sees only linear relationships, squeezes
the plant into one number, ignores slow drift, and accepts any attack that keeps tag relationships consistent.
Published practice answers this with layers:

- *Process invariants and physics checks* (actuator command vs response, redundant sensors) catch attacks that
  break physics even when statistics look normal (Adepu & Mathur, SWaT invariants,
  [Cybersecurity 2021](https://link.springer.com/article/10.1186/s42400-021-00069-7)).
- *Stealthy attacks* that stay under a per-second threshold are bounded by *stateful* residual tests such as
  CUSUM, which accumulate small persistent deviations (Urbina et al., CCS '16,
  [NIST](https://csrc.nist.gov/pubs/conference/2016/10/24/limiting-the-impact-of-stealthy-attacks-on-ics/final)).
- *Ensembles* of industrial IDSs beat the best single one on SWaT and WADI (eTaF1 +11 to +12 points), but only
  with weights optimised on the evaluation data; plain OR was too noisy (160 false-positive alarms on SWaT), AND
  missed almost everything, and "≥ 2 of n" sat between (Wolsing et al., 2023,
  [paper](https://www.comsys.rwth-aachen.de/fileadmin/papers/2023/2023-wolsing-ensemble-iids.pdf)). With 25
  validation events we cannot fit weights honestly, so we use the simple rules and choose one of them on validation.
- HAICon 2020 winners built on a forecasting model and gained from ensembling over several time windows
  ([Shin et al., CSET '21](https://cset21.isi.edu/papers/cset21-1.pdf)).
- HAI 22.04 has 58 attacks in 4 test files, "significantly more difficult to detect" (about 4× HAI 21.03 by the
  authors' baseline TaPR), and no per-process labels ([icsdataset/hai](https://github.com/icsdataset/hai)). No
  file of it has been read by this project.

**Decision:**

1. **Five layers, each an ordinary detector** (fit on train data only, scored causally, smoothed 10 s, anchored at
   its own stable 1 false alarm/day line on the attack-free train tail, ADR 0006):
   - `pca` (exists): broken linear relationships across the plant.
   - `cnn` (exists): time-aware; a causal 1D-CNN forecaster over a 60 s window.
   - `subsystem` (new): one PCA per process (tag prefix `P1_` boiler, `P2_` turbine, `P3_` water treatment, `P4_`
     HIL; every other tag, e.g. 23.05's `x1001_…` DCS points, in one extra group; a group needs ≥ 2 varying
     tags). A process is reconstructed from its own tags only, so another process cannot explain an attack away.
     Group score = max per-tag residual in train-tail standard deviations (as `pca`), divided by the group's 99.9th
     percentile on the train tail so groups share a scale; layer score = the max over groups.
   - `physics` (new): declared command → response and redundant-sensor pairs, each a linear model of the target on
     its inputs at lags {0, 1, 2, 3, 5, 10, 20, 30} s, fit by least squares on fit data. Score = max over pairs of
     the absolute residual in train-tail standard deviations. Pairs (identical names in 21.03, 22.04 and 23.05):
     valve position vs demand `P1_{FCV01,FCV02,FCV03,LCV01,PCV01,PCV02}Z ← …D`; raw vs converted flow
     `P1_FT0{1,2,3}Z ← P1_FT0{1,2,3}`; flow vs its valve `P1_FT0{1,2,3} ← P1_FCV0{1,2,3}Z`. A pair whose tag is
     missing or constant on fit data is skipped and recorded (21.03 `P1_PCV02D` is constant).
   - `drift` (new): residual channels = the per-tag residuals of a plant-wide PCA plus the `physics` residuals. Each
     channel's trailing 900 s mean, in units of the standard deviation of that same trailing mean on fit data.
     Score = max over channels; NaN until 930 s of a file have been seen (900 s window after the 30 s physics
     lag; no score beats a guessed one).
   All hyperparameters above are fixed here, not tuned.
2. **Fusion: k-of-n vote.** Layer *i* fires when its score exceeds `k × anchor_i`; its firing is held `W` s; the
   alarm is on while at least `m` layers are held. One shared `k` (the anchors already equalise the layers' false
   alarm rates). Grid: `m` ∈ {1, 2, 3}, `W` ∈ {0, 30, 60, 120} s, `k` 64 log-spaced values in [0.25, 8.0] (the
   ADR 0012 range; 21.03 choices hit the old lower edge). Chosen by the ADR 0009 rule unchanged: max validation
   eTaPR F1 subject to ≤ 1 false alarm/day on all attack-free validation time, knife-edge guard ±1 step in `k`,
   ties to fewer false alarms then larger `k`.
3. **Same piles as ADR 0009.** Fit on 21.03 train1–3 (train tail = last 15%, purge 60 s); every choice on
   validation = test2 + test4; held-out = test1 + test3 + test5, read once after the parameters are frozen.
   23.05 is never used to develop, choose or tune anything. During development only train and validation data are
   read; held-out labels are read by the single validation run that writes the frozen file.
4. **Candidates:** `layered` (the vote, the declared candidate), each new layer alone (`subsystem`, `physics`,
   `drift`, chosen by the single-detector rule, diagnostic), and the **PCA champion copied verbatim** from
   `evals/frozen/hai-21.03.json` (k = 0.7937, not re-chosen) as the reference.
5. **Champion rule (ADR 0007, unchanged):** on held-out 21.03, `layered` replaces PCA only if its eTaPR F1 CI is
   clear of PCA's and higher, or the CIs overlap and it has fewer false alarms/day. Also reported: a **paired**
   bootstrap (same event blocks for both) of the F1 and false-alarm differences, layered − PCA, with 95% CIs. A
   "win" is claimed in prose only when a CI excludes zero in layered's favour; otherwise "no clear difference".
   The frozen record is `evals/frozen/hai-21.03-layered.json` (the `frozen.json` schema, so Phase 4's parser reads
   it; Phase 4 serves only a PCA champion and refuses any other with `ErrUnsupportedRule`).
6. **Final exam on HAI 22.04, once.** `just layered-exam` on the Mac: fetch 22.04 from the Kaggle mirror
   (`icsdataset/hai-security-dataset`, folder `hai-22.04`), ingest, retrain every layer on 22.04 train1–6 with the
   21.03 hyperparameters and seed, recompute anchors on the 22.04 train tail, apply the frozen parameters, write a
   lock, then read the labels of test1–4 once. Same guards as ADR 0009 item 7 (params hash, same hyperparameters,
   clean tree, lock in `evals/results/`). The headline is the frozen champion and `layered` beside PCA, whatever
   the result.
7. **23.05, post-exam, not a clean test.** The same frozen parameters scored on 23.05 test1+2 with a report
   titled "post-exam (23.05 labels were read before this design), not a clean test". It runs once (own lock) and
   no choice is made from it.

**Alternatives considered:**
- *Optimised weighted voting or a learned stacker* (Wolsing et al.): best published numbers, but tuned on the test
  data there; with 25 events it would overfit. Revisit with more labelled sites.
- *Per-layer `k`*: five free multipliers on 25 events; one shared `k` plus `m` and `W` keeps the grid small.
- *Tune the layers' hyperparameters (pairs, lags, drift window) on validation*: more choices on few events; they
  are fixed by domain reasoning here instead, and any later change needs an amendment below.
- *Final exam on 23.05 again*: its labels are spent; 22.04 is the only untouched HAI release.
- *Graph neural nets / transformers (GDN, Anomaly Transformer)*: heavier, and Kim et al. (AAAI '22) show many such
  gains vanish without point adjustment ([arXiv 2109.05257](https://arxiv.org/abs/2109.05257)).

**Consequences:** Five detectors cost five fits (the CNN dominates; the whole 21.03 validation run took 5.5 min
on a 4-core cloud CPU). The vote cannot be
served by Phase 4 until the new layers are ported; until then a layered champion is evaluation-only. Layers are
correlated (`subsystem` and `drift` reuse PCA ideas), so `m ≥ 2` votes are not independent evidence. 22.04's
test files have no per-process labels, so per-process recall is not reported there.

**Verification:** unit tests per layer on synthetic data (a stuck valve is caught by `physics`, a slow bias by
`drift`, a one-subsystem break by `subsystem`; all causal: scores at t do not change when the future changes); the
vote against hand-worked masks; the pipeline test asserts held-out and exam labels are read only after the frozen
file is written and that the PCA reference equals the committed champion.

**Amendments after development** (none changes a design choice; each is listed so the record stays honest):
- *Wording before any result:* "any other prefix is its own group" became "every other tag in one extra group, a
  group needs ≥ 2 varying tags" (commit `76ae5b5`, before the first run).
- *Development pass:* one run on 21.03 train + validation only (no held-out or exam data) checked that every layer
  fits and scores (script and log: `evals/results/dev/`, 2026-12-20 00:43–00:50 UTC). It showed the vote below PCA on validation (F1 0.47 vs 0.55). No layer, pair, lag, window or grid
  was changed after it; the validation run below is the pre-registered design.
- *Validation run:* `hai-21.03-layered-20261220T005004Z`, git `76ae5b5` (clean), parameters sha256 `eaafae90…`.
  The PCA reference reproduces the committed held-out numbers exactly (F1 0.743, 21/25, 0.36 FA/day).
- *Plans:* `evals/configs/hai-22.04-layered-exam.yaml` and `hai-23.05-layered-post-exam.yaml` pin that hash. The
  22.04 files are verified against upstream's Git LFS SHA-256 (`scripts/hai-22.04.sha256`, read from the LFS
  pointers; no 22.04 content was downloaded in development).
- *Label column:* 22.04 names its label `Attack`; label lookup is now case-insensitive (`attack`, `label`).
- *Tie-breaks and guard, as the code runs:* within one (m, W) the ADR 0009 key applies (guarded F1, then fewer
  false alarms, then larger `k`); across (m, W) an exact tie keeps the first in loop order (smaller `m`, then
  smaller `W`). One `k` step on this grid is ±5.7%, so the knife-edge guard is ±5.7% rather than ADR 0009's ±5%.
- *AUROC of the vote* is that of its unheld statistic (m-th largest layer score / anchor), labelled so in reports.
