# `check_scorer.v1` (contract version 1.0.0)

Fitted control checks written as numbers, so the Go alert service reproduces the Python score (ADR 0029, 0030).
Producer: `model/` (`grid_model.export_checks`). Consumer: `serve/alerts` (`internal/scorer`).

| File | What it is |
|---|---|
| `check_scorer.schema.json` | JSON Schema (2020-12) of the artifact |
| `../fixtures/check_scorer/21.03/check_scorer.json` | Golden artifact: six checks fitted on the 600 s `train1` fixture (test only, not a real model) |
| `../fixtures/check_scorer/21.03/frozen_checks.json` | The alarm rule it runs under, shaped like `evals/frozen/hai-checks.json` |
| `../fixtures/check_scorer/21.03/test1_reference.csv` | Python scores and seconds over the line on the `test1` fixture |

## Score

```
expected = offset + (target change_s seconds ago, or 0 if change_s is 0)
         + sum over inputs and lags of weight x (reading lag seconds ago - centre)
           held inside [low, high], unless the target itself is outside that range
ratio    = |mean of (target - expected) over the last smooth_seconds| / limit
score    = the largest ratio of any check; NaN until every lag has a reading, and again after a missing one
alarm    = score > line, and for hold_s seconds after        (both from the frozen alarm rule; NaN never alarms)
```

## Tests

- Producer: `model/tests/test_export_checks.py` refits on the fixture and requires the golden numbers
  (`UPDATE_GOLDEN=1` rewrites them).
- Consumer: `serve/alerts/internal/parity` requires Python's scores (relative 1e-9) and alarm runs; `internal/scorer`
  refuses another schema, major version, unknown fields and unknown tags.
- Schema: `contracts/python/tests/test_serving_contracts.py`.

## Changing it

As `pca_scorer.v1`: an optional field is a minor bump with the Go loader updated in the same PR; anything else is `v2` and an ADR.
