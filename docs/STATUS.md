# Status

Current phase: 2 (mini model), first PR in review. Phase 1 PRs #1 and #2 merged; open items below.
Dataset: HAI 21.03 (ADR 0002). Ingest: all 8 files in 4.35 s on 4 cores; 45 tests pass.
Phase 2: 4 detectors trained and scored (ADR 0006, Accepted); PCA leads.

Open items, Phase 1 (see the roadmap in `ingest/README.md`): forward-fill policy, out-of-range checks,
≥1M rows/s/core (now ~373k on 4 cores), `hai-replay`. `sensor_frame.v1` contract merged (ADR 0008, accepted).
ADRs 0002–0005 are Proposed: accept or amend.

Open items, Phase 2 DoD (see `model/README.md`): ONNX export + parity test + model card
(`model_artifact.v1`, needs onnx/onnxruntime approval), MLflow or an ADR for run.json-only tracking,
Rust/Python windowing golden test (needs `serve/infer`), CI smoke-train (Actions not running),
switch `model/` to the `sensor_frame` package loader. ADRs 0006 and 0007 accepted.

Next (Phase 3): labelled validation set, then hybrid PCA tripwire + CNN confirm (ADR 0007).

| Phase | Gate | Date |
|---|---|---|
| 1 Data pipeline | in progress | |
| 2 Mini model | in progress: 1/6 DoD items pass (reproducibility) | 2026-12-19 |
| 3 Evals | not started | |
| 4 Serving | not started | |
| Dashboard | not started | |
| 5 Agents | not started | |
| 6 Business case | not started | |
