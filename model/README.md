# model: Phase 2 anomaly detectors (Python)

Learns how the plant behaves in normal operation from the HAI train files, then gives every second of
the test files an anomaly score. Standard: [`docs/standards/02-model.md`](../docs/standards/02-model.md).
Decision and results: [ADR 0006](../docs/adr/0006-phase2-detectors-and-threshold-rule.md).

## What is here

| Detector | File | Idea |
|---|---|---|
| z-score | `models/zscore.py` | Largest per-tag deviation from its train mean, in train standard deviations. |
| PCA | `models/pca.py` | Reconstruct all tags from the principal components that explain 99% of variance; score the worst tag's miss. |
| Isolation Forest | `models/iforest.py` | How easily one second is isolated from normal seconds. |
| 1D-CNN (primary) | `models/cnn.py` | Causal dilated CNN forecasts every tag one second ahead from the last 60 s of all tags; score the worst tag's miss. |
| LSTM autoencoder | `models/lstm_ae.py` | Squeeze the last 60 s of all tags through a small bottleneck and rebuild them; score how badly the rebuild misses ([ADR 0025](../docs/adr/0025-lstm-autoencoder-challenger.md)). |
| Control loops | `models/loop.py` | Per documented control loop, predict the commands from setpoint and reading, and the reading from the commands; score the worst miss ([ADR 0028](../docs/adr/0028-control-loop-challenger.md)). |
| Control checks | `models/checks.py`, `configs/checks.yaml` | 20 linear checks on documented control relationships (command, valve position, process, second copy); each alarm names the loop that does not add up ([ADR 0029](../docs/adr/0029-control-checks.md)). `export_checks.py` writes them for the alert service (ADR 0030). |

All of them share one pipeline (`train.py`):

1. Read `sensor_frame.v1` splits from `data/processed/hai/<version>/` through the shared `sensor_frame` package
   (`contracts/python`), which refuses any split whose manifest is missing, has the wrong contract or dataset
   version, or whose output hashes don't match (`data.py`).
2. Hold out the last 15% of train rows **by time** as validation (`sensor_frame.time_holdout`), dropping the 60 s
   of fit rows before it (`purge_seconds`). Drop tags that are constant on the fit data.
   Fit the normaliser on the fit rows only.
3. Fit the detector. Smooth raw scores with a trailing 10 s mean (causal, so it can run live).
4. Freeze the alarm threshold on validation: the lowest threshold above which every value gives at most
   1 false-alarm event per day.
5. Only then read the test splits, without their labels, and score them once. Releases still waiting for their one-shot
   exam are refused (`RELEASES_READ` in `data.py`).

## Run it

```bash
just fetch-hai && just ingest              # Phase 1 output, once
uv sync --all-packages   # from the repo root: one shared environment (ADR 0022)
cd model
uv run grid-model train configs/pca.yaml --artifacts ../artifacts/runs
uv run grid-model export-pca configs/pca.yaml --out ../artifacts/serving/hai-21.03-pca.json  # for serve/alerts
```

`export-pca` fits the PCA exactly as Phase 3 did and writes a `pca_scorer.v1` artifact for the alert service
(ADR 0011); `just alerts-parity` runs it with a reference split and checks the Go service against it.

Each run writes `artifacts/runs/<name>-<config hash>/`: `config.resolved.json`, `run.json` (git SHA, seed,
manifest hashes, tags used and dropped, normaliser, threshold and how it was chosen, model description,
library versions) and `test_scores.parquet` (per-second score and alarm). The config hash is the same in every checkout.

## Test and check

```bash
just check-model     # ruff format + ruff + pyright strict + pytest
```

Tests build a small synthetic `sensor_frame.v1` dataset in a temp dir (`tests/conftest.py`), so no data
download is needed. They include an end-to-end smoke run of seven of the detectors; the others have their own tests.

## Contracts

Consumes `sensor_frame.v1` (via its manifest). Produces `pca_scorer.v1` (`grid_model.export`, ADR 0011).
`model_artifact.v1` (ONNX + `model_card.json`) comes with a neural champion.

## Known limits

- Nothing here compares scores with attack labels. [`evals/`](../evals/README.md) does, with eTaPR (our implementation,
  checked against a line-by-line port of the reference code) and bootstrap intervals.
- Tags constant in train (22 in HAI 21.03, mostly pump and mode switches) are dropped, so an attack that only
  flips one of them is invisible to every detector.
- Validation is the tail of `train3`; it holds no attacks, so the threshold controls false alarms but is not
  tuned for recall.
- No ONNX export, model card or experiment tracker yet; see [`docs/ROADMAP.md`](../docs/ROADMAP.md).
