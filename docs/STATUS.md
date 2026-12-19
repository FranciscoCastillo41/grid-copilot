# Status

Current phase: 2 (mini model), first PR in review. Phase 1 PR merged; its open items stay below.
Dataset: HAI 21.03 (ADR 0002). Phase 2: 4 detectors trained and scored (ADR 0005, Proposed); PCA leads.

Open items, Phase 1 (see `ingest/README.md`): forward-fill policy, range checks, 1M rows/s/core,
`hai-replay`, `sensor_frame.v1` contract files, accept ADRs 0002-0004.

Open items, Phase 2 DoD (see `model/README.md`): ONNX export + parity test + model card
(`model_artifact.v1`, needs onnx/onnxruntime approval), MLflow or an ADR for run.json-only tracking,
Rust/Python windowing golden test (needs `serve/infer`), CI smoke-train (Actions not running),
labelled validation set decision (Phase 3), accept ADR 0005.

Next (Phase 3): labelled validation set, then hybrid PCA tripwire + CNN confirm (ADR 0006).

| Phase | Gate | Date |
|---|---|---|
| 1 Data pipeline | in progress | |
| 2 Mini model | in progress: 1/6 DoD items pass (reproducibility) | 2026-12-19 |
| 3 Evals | not started | |
| 4 Serving | not started | |
| Dashboard | not started | |
| 5 Agents | not started | |
| 6 Business case | not started | |
