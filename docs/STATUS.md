# Status

Current phase: 3 (evals). Phases 1, 2 and 3 merged. Final exam (HAI 23.05) run once on 2026-12-19: PCA 13/52 attacks, 2.22 FA/day, eTaPR F1 0.221 (`docs/phase3-scorecard.md`).
Dataset: HAI 21.03 (ADR 0002); 23.05 label files supported for the exam. ADRs 0006, 0007, 0009 accepted.

Open items, Phase 1 (see the roadmap in `ingest/README.md`): forward-fill policy, out-of-range checks,
≥1M rows/s/core (now ~373k on 4 cores), `hai-replay`. Contract `sensor_frame.v1` merged (ADR 0008). ADRs 0002–0005 Proposed.

Open items, Phase 2 DoD (see `model/README.md`): ONNX export + parity test + model card
(`model_artifact.v1`, needs onnx/onnxruntime approval), MLflow or an ADR for run.json-only tracking,
Rust/Python windowing golden test (needs `serve/infer`), CI smoke-train.

Phase 3 (ADR 0009): split fixed before results; rules frozen on 21.03 test2+test4; champion PCA. Held-out 21.03:
21/25 caught, 0.36 FA/day, median TTD 24 s (`docs/phase3-scorecard.md`). Final exam run once (above).
Follow-up (ADR 0012, not the exam): per-site recalibration on 23.05, two whole-file folds, learning curve over
labelled attacks, shift diagnosis; `just eval-recal` on the Mac writes `evals/results/hai-23.05-recal.md`,
`evals/sites/*.json` (per-site params for Phase 4) and the scorecard's recal block. Why 21.03 and 23.05 differ
(tags, attack design, labels, cited research): `docs/why-21.03-and-23.05-differ.md`.
Open: eval_report.v1 contract, ablations, CI regression gate, eTaPR goldens from the real reference.

Phase 4 (`serve/alerts`, ADR 0011): PCA scored in Go from `pca_scorer.v1` + frozen params (pinned by sha256), incident
engine, append-only SQLite log, outbox webhooks, REST + SSE with an OpenAPI 3.1 contract (`alerts_api.v1`), scoped
tokens and per-site calibration. Benchmarks in `serve/BENCHMARKS.md`. Open: full-HAI parity (wire the exporter to
`fit_pipeline`), `docker compose up` on the Mac, Grafana JSON, the site calibration procedure.

Layered detector (ADR 0013): subsystem PCA, physics checks, slow drift and a k-of-n vote, frozen on 21.03.
Held-out: the vote catches 23/25 but eTaPR F1 0.476 vs PCA 0.743 (paired difference excludes zero); PCA stays
champion (`docs/layered-scorecard.md`). ADR 0015 gated the vote so alarms end with the evidence: held-out second
look F1 0.638 at 0.36 FA/day, still below PCA (paired −0.105 [−0.229, −0.006]); PCA stays champion. Frozen v2
(`a0508526…`) was examined once on HAI 22.04 (clean, 2026-12-21): PCA F1 0.499 (28/58, 1.98 FA/day), gated vote 0.381
(paired −0.119 [−0.243, +0.007]); PCA stays champion; the physics layer alarmed almost continuously on 22.04 test.

| Phase | Gate | Date |
|---|---|---|
| 1 Data pipeline | in progress | |
| 2 Mini model | in progress: 1/6 DoD items pass (reproducibility) | 2026-12-19 |
| 3 Evals | in progress: harness, 21.03 results and the 23.05 exam done; regression gate open | 2026-12-19 |
| 4 Serving | in progress: Go alert service built (ADR 0011); parity, chaos, load, race and fuzz tests pass; compose and full-HAI parity pending | 2026-12-20 |
| Dashboard | in progress: UX spec (`docs/design/operator-dashboard.md`), alarm feed, incident, copilot panel, similar incidents, verdict and resolve, sidebar, keyboard; gates on (axe, snapshots, budgets, e2e) | 2026-12-21 |
| 5 Agents | in progress: copilot (ADR 0019, `explanation.v1`) and 60-incident golden-set suite built; red team (ADR 0023): 0 generated attacks through, blind round 2 (never tuned on) 51 of 155 through and 3 of 73 correct texts refused, 0 planted instructions published; first real-model run (`just eval-copilot`) and judge labels pending | 2026-12-21 |
| 6 Business case | in progress: case, appendix, sensitivity, pilot proposal and demo script generated from the eval reports (ADR 0021); base case loses money, break-even points named; explanation quality and measured LLM cost pending | 2026-12-21 |
