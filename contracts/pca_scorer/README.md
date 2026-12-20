# `pca_scorer.v1` (contract version 1.0.0)

A fitted PCA detector written as numbers, so the Go alert service reproduces the Python score exactly
(ADR 0011). Producer: `model/` (`grid_model.export`). Consumer: `serve/alerts` (`internal/scorer`).

| File | What it is |
|---|---|
| `pca_scorer.schema.json` | JSON Schema (2020-12) of the artifact |
| `../fixtures/pca_scorer/21.03/pca_scorer.json` | Golden artifact: PCA fitted on the 600 s `train1` fixture (test only, not a real model) |
| `../fixtures/pca_scorer/21.03/test1_reference.csv` | Python scores and alarms on the `test1` fixture, at the frozen line and at a fixed test line |
| `../fixtures/pca_scorer/21.03/test1_reference.json` | The two alarm lines |
| `../fixtures/pca_scorer/21.03/frozen_params.json` | Copy of Phase 3's `evals/frozen/hai-21.03.json` (PR 6), params sha256 `45030e1a…` |

## Score

```
z      = (x[tags] - normaliser.mean) / normaliser.std
recon  = ((z - pca.mean) · componentsᵀ) · components + pca.mean
raw    = max over tags of |z - recon| / residual_scale      (NaN if any used tag is missing)
score  = mean of the valid raw scores in the last smooth_seconds seconds (NaN if raw is NaN);
         restarts at every gap in the 1 Hz stream
alarm  = score > k × anchor        (k from the frozen params file; "NaN never alarms")
```

## Tests

- Producer: `model/tests/test_export.py` refits on the fixture and requires the golden numbers to 1e-9
  (`UPDATE_GOLDEN=1` rewrites them).
- Consumer: `serve/alerts/internal/parity` scores the `test1` Parquet in Go and requires the reference scores
  (relative 1e-9; measured 2e-14) and identical alarm runs at both lines; `internal/scorer` refuses an
  artifact with another schema, major version, detector or an unknown field.
- Schema: `contracts/python/tests/test_serving_contracts.py` validates the golden artifact.

## Changing it

Additive optional field: minor bump (the Go loader rejects unknown fields, so add the field there in the same
PR). Anything else: `pca_scorer.v2`, an ADR, and the consumer updated in the same PR.
