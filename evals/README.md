# evals: Phase 3 honest scoring

Scores every detector and the hybrid rules on HAI, chooses alarm lines on labelled validation only, and runs the
final exam once. Standard: [`docs/standards/03-evals.md`](../docs/standards/03-evals.md). Protocol:
[ADR 0009](../docs/adr/0009-phase3-evaluation-protocol.md). Results: [`docs/phase3-scorecard.md`](../docs/phase3-scorecard.md).

## Run it

```bash
just eval              # smoke suite: tests on synthetic data, incl. full validate + exam flow (~30 s)
just eval-validate     # 21.03: fit, calibrate on test2+test4, freeze, score held-out once (~20 min, CNN on CPU)
just eval-seeds        # CNN drift study: 5 seeds, validation only (~1 h)
just eval-lstm         # ADR 0025: four LSTM autoencoder versions vs PCA on 21.03 (~1.5 h on 4 CPU cores)
just eval-lstm-seeds   # its declared version with other seeds, validation only (~20 min a seed)
just eval-loop         # ADR 0028: four control-loop detectors vs PCA on 21.03 (~4 min on 4 CPU cores)
just eval-checks       # ADR 0029: choose the control checks' alarm line on 21.03 and 22.04 (~2 min)
just checks-parity     # ADR 0030: export the checks for the alert service and compare it with Python (~30 s)
just checks-exam       # ADR 0029: HAI 23.05, once; `--rehearse` runs the same path on 22.04
just fetch-care && just eval-care  # ADR 0026, ONCE: real wind turbines (5.5 GB download), needs no HAI data
just fetch-hot && just eval-hot-develop && just eval-hot  # ADR 0027, ONCE: siblings and relearning on real turbines (10 GB)
just final-exam        # ONCE, on the Mac: fetch + ingest 23.05, retrain, apply evals/frozen/hai-21.03.json
just eval-recal        # ADR 0012 follow-up, NOT the exam: per-site recalibration on 23.05 (Mac, after the exam)
uv run evals compare-scores <run A> <run B>   # Phase 2 runs of one config on two machines
just eval-copilot      # Phase 5 (ADR 0019): the copilot on the golden set with a real model (see copilot/configs)
uv run evals copilot-golden                   # rebuild evals/golden/copilot-golden-v1.json (seeded, byte-identical)
just eval-copilot-redteam  # ADR 0023: attack the copilot (scripted worst-case model; --config for real models)
uv run evals copilot-redteam-corpus           # rebuild evals/golden/copilot-redteam-v1.json (seeded, byte-identical)
```

`evals exam` refuses:

- a dirty tree, or one whose state git cannot tell;
- a plan, frozen file or detector config that is not committed as it stands;
- a frozen file whose parameters do not hash to the value in the plan;
- configs whose hyperparameters differ from the reference configs, or from the hashes in the frozen file (files frozen
  before 2026-12-22 hold none);
- a release whose exam labels were already read, under any plan name. A lock is written to `evals/results/` before the
  labels are read. Only a plan marked `post_exam: true` may read them again, and its report says it is not a clean test.

`checks-exam` and `hot-exam` also refuse such a tree and an uncommitted plan or frozen file, and `checks-exam` a spent
release. `--rehearse` runs on development data, so it neither checks nor writes a lock.

Commit the exam's report and its lock together, and add the release to `RELEASES_READ` in `grid_model.data`. Until then
`grid-model train`, validation, seed studies, recalibration and the control checks (development, rehearsal and
`checks-export --reference`) refuse to touch its test files. HAI 20.07 is the one release still waiting.

## What is here

| Module | Job |
|---|---|
| `etapr.py` | eTaPR (θp 0.5, θr 0.1, δ 0), vectorised; tested against a line-by-line port of the reference |
| `events.py` | Tracks, events caught, strict false alarms (post-attack ones counted separately), time to detect |
| `metrics.py` | One rule on one pile: all metrics + 95% bootstrap CIs over event blocks |
| `fusion.py` | Single, cascade, AND, blend; causal; lines relative to label-free train-tail anchors |
| `calibrate.py` | Max validation eTaPR F1 under 1 FA/day with a ±1-grid-step knife-edge guard |
| `pipeline.py` | `run_validation` (freeze before held-out labels), `run_exam` (lock before exam labels), seed study |
| `care_data.py`, `care.py` | ADR 0026: real wind turbines (CARE to Compare): one model per turbine-year, line chosen on farm A, farms B and C read once |
| `care_drift.py` | ADR 0027: exploratory check on the spent farms of whether drift caused the healthy-turbine alarms (`just eval-care-drift`) |
| `drift.py` | Score-noise sensitivity, Phase 2 score-file comparison |
| `copilot_golden.py` | ADR 0019: 60 synthetic incidents with known causes (15 each: sensor fault, process upset, possible attack, unknown), patterned on HAI |
| `copilot_redteam.py` | ADR 0023: red team: tampered explanations against the checker, planted instructions against the whole copilot; generated corpus plus blind held-out rounds; results in `results/redteam/` |
| `copilot_suite.py` | ADR 0019: runs the copilot on them; schema, replayed grounding, cause accuracy (bootstrap CI), cost, time, gate; optional LLM judge (`configs/copilot-judge-rubric.md`) and its calibration against human labels |

## Known limits

- **eTaPR has not been checked against the authors' own code,** only against our line-by-line port of it
  (`tests/reference_etapr.py`). `tests/golden/make_etapr_golden.py` (instructions inside) writes
  `tests/golden/etapr_reference.json` from their code; the test that reads it skips until then.
- **"0 false alarms/day" can mean "always in alarm".** An alarm that touches an attack is not a false alarm, and one that
  never ends touches them all. Two published rows are like that: Isolation Forest at "n=0 FA feedback" in
  `hai-23.05-recal.md` (52/52 caught, 100% of normal time in alarm) and the physics checks in
  `hai-22.04-layered-exam.md` (about 73%). New HAI reports have a "Normal time in alarm" column.
- **The frozen Isolation Forest line cannot be reached.** Its score stops at 1 and the line is 4.0 × 0.571 on 21.03, so
  its 0 caught and 0 false alarms come from a tie-break, not from the detector.
- **`config_hash` in reports made before 2026-12-22 includes the absolute path of the checkout,** so the same config has
  another hash on another machine. Compare their `plan`, seed and `model` fields instead.
- The turbine tests (ADR 0026 and 0027) have one lock per plan name, so a renamed plan could read their data again.
- No `eval_report.v1` contract, ablations or CI regression gate yet; see [`docs/ROADMAP.md`](../docs/ROADMAP.md).
- 23.05 label files carry no per-process columns, so the exam has no per-process breakdown.
