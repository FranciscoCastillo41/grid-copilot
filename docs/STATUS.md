# Status

Current phase: 2 (mini model), first PR in review. Phase 1 PRs #1 and #2 merged; open items below.
Dataset: HAI 21.03 (ADR 0002). Ingest: all 8 files in 4.35 s on 4 cores; 45 tests pass.
Phase 2: 4 detectors trained and scored (ADR 0006, Accepted); PCA leads.

Open items, Phase 1 (see the roadmap in `ingest/README.md`): forward-fill policy, out-of-range checks,
≥1M rows/s/core (now ~373k on 4 cores), `hai-replay`. Contract `sensor_frame.v1` merged (ADR 0008). ADRs 0002–0005 Proposed.

Open items, Phase 2 DoD (see `model/README.md`): ONNX export + parity test + model card
(`model_artifact.v1`, needs onnx/onnxruntime approval), MLflow or an ADR for run.json-only tracking,
Rust/Python windowing golden test (needs `serve/infer`), CI smoke-train (Actions not running),
switch `model/` to the `sensor_frame` package loader. ADRs 0006 and 0007 accepted.

Phase 4 (`serve/alerts`, ADR 0011): PCA scored in Go from `pca_scorer.v1` + frozen params (pinned by sha256), incident
engine, append-only SQLite log, outbox webhooks, REST + SSE. Benchmarks in `serve/BENCHMARKS.md`. Open: full-HAI parity
(needs PR 6's `fit_pipeline` for the exporter), `docker compose up` on the Mac, OpenAPI + Grafana JSON, API auth.

Next (Phase 3): labelled validation set, then hybrid PCA tripwire + CNN confirm (ADR 0007).

| Phase | Gate | Date |
|---|---|---|
| 1 Data pipeline | in progress | |
| 2 Mini model | in progress: 1/6 DoD items pass (reproducibility) | 2026-12-19 |
| 3 Evals | not started | |
| 4 Serving | in progress: Go alert service built (ADR 0011); parity, chaos, load, race and fuzz tests pass; compose and full-HAI parity pending | 2026-12-19 |
| Dashboard | not started | |
| 5 Agents | not started | |
| 6 Business case | not started | |
