# 02 · Mini model (Python) — `model/`

**Goal:** train a small model from scratch that scores each time window for anomaly (fault or attack), beats simple baselines on phase-3 evals, and exports to ONNX for phase 4.

## Approach standard

1. **Baselines first**, committed and evaluated before any neural model: per-tag rolling z-score, PCA reconstruction error, Isolation Forest.
2. **Primary model:** small, trained from scratch, e.g. a forecasting or reconstruction model (1D-CNN/TCN or a tiny transformer, ≤ 5M parameters) over sliding windows. Anomaly score = prediction/reconstruction error, normalised per tag.
3. **Optional:** a tiny transformer language model on tokenised sensor sequences, as a stretch to show from-scratch LM skills, judged by the same evals.
4. Every architecture choice gets an ADR with the eval numbers that justified it.

## Data and leakage rules

- Read only `sensor_frame.v1` Parquet with a valid manifest.
- Splits by time: train on HAI train files, tune on a held-out tail of train (or a designated validation file), report on test files only at the end. The test set is not used for thresholds or early stopping.
- Normalisation statistics are fitted on train only and shipped with the model.
- Windowing code is shared with `serve/infer` via the contract (same window length, stride, feature order) and tested against a golden fixture so training and serving cannot drift.

## Training standards

- Config: one `pydantic` model per run, loaded from `configs/*.yaml`; the resolved config is saved with the run.
- Determinism: seeds for Python, NumPy and PyTorch; deterministic algorithms on where available; record library versions.
- Tracking: every run logs config, git SHA, dataset manifest hash, metrics curves and artifacts (MLflow local, or W&B).
- Runs on a laptop CPU/consumer GPU: a full training run ≤ 30 min; a smoke run on the fixture ≤ 60 s (runs in CI).
- Code layout: `data.py` (loading/windowing), `models/` (one file per architecture), `train.py`, `export.py`. No notebooks in `src/`; notebooks live in `notebooks/` and are not imported.

## Export

- ONNX export with fixed input names/shapes from the contract; parity test: ONNX Runtime vs PyTorch outputs within 1e-5 on the fixture.
- `model_card.json` (contract `model_artifact.v1`): architecture, params, training data version, normaliser stats, window spec, threshold(s) and how they were chosen, eval report id, known limitations.

## Non-negotiables

- No test-set peeking. No random splits.
- No model ships without an eval report id from phase 3.
- No hyperparameter that changes behaviour lives only in code; it is in the config.

## Definition of Done

- [ ] Three baselines and one primary model trained and tracked
- [ ] Training reproducible: two runs with the same seed give metrics within a documented tolerance
- [ ] ONNX export + parity test passing; model card complete
- [ ] Shared windowing golden test passing in Python and Rust
- [ ] CI smoke-trains on the fixture
- [ ] ADR for the chosen architecture with eval evidence
