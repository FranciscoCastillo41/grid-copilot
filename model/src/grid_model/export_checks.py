"""Export fitted control checks as a `check_scorer.v1` artifact (ADR 0030), for the Go alert service.

The checks are linear, so the artifact is their numbers. A fitted input is standardised per lag; here the
standardisation is folded into the weights, and each input keeps one centre so the sums stay small.
"""

from __future__ import annotations

import numpy as np

from grid_model.data import Split
from grid_model.models.base import FloatArray
from grid_model.models.checks import CheckSet

SCHEMA_VERSION = "check_scorer.v1"
CONTRACT_VERSION = "1.0.0"


def check_scorer(
    checks: CheckSet, input_tags: list[str], normal: list[FloatArray], provenance: dict[str, object]
) -> dict[str, object]:
    """The artifact as a JSON-ready dict. `input_tags` are the plant's own names for the checks' columns, and
    `normal` its attack-free readings, for each tag's usual level."""
    if not checks.lines:
        raise ValueError("fit the checks before exporting them")
    if len(input_tags) != len(checks.tags):
        raise ValueError(f"{len(input_tags)} input tags for {len(checks.tags)} fitted columns")
    values = np.concatenate(normal)
    levels = zip(values.mean(axis=0).tolist(), values.std(axis=0).tolist(), strict=True)
    exported = []
    for check, line, limit in zip(checks.checks, checks.lines, checks.limits, strict=True):
        shape = (len(check.inputs), check.lags.size)
        mean, weights = line.mean.reshape(shape), (line.weights / line.scale).reshape(shape)
        centres = mean[:, 0]
        exported.append(
            {
                "name": check.config.name,
                "loop": check.config.loop,
                "meaning": check.config.meaning,
                "target": input_tags[check.target],
                "change_s": check.config.change_s,
                "inputs": [
                    {"tag": input_tags[i], "centre": float(c), "weights": w.tolist()}
                    for i, c, w in zip(check.inputs, centres, weights, strict=True)
                ],
                "offset": float(line.intercept - np.sum(weights * (mean - centres[:, None]))),
                "low": line.low,
                "high": line.high,
                "limit": limit,
            }
        )
    return {
        "schema_version": SCHEMA_VERSION,
        "contract_version": CONTRACT_VERSION,
        "input_tags": list(input_tags),
        "normal": [{"mean": m, "std": s} for m, s in levels],
        "lags_s": list(checks.config.lags_s),
        "smooth_seconds": checks.config.smooth_s,
        "checks": exported,
        "provenance": {**provenance, "skipped": checks.skipped, "missing_tags": checks.missing},
    }


def check_reference_rows(checks: CheckSet, split: Split, line: float) -> list[tuple[int, float, bool]]:
    """(timestamp ms, score, over `line`) per second, for `alerts parity`. The score is the worst check's
    ratio, NaN until every check has enough history (where `ratios` is 0)."""
    start = max(c.warmup for c in checks.checks) + checks.config.smooth_s
    rows: list[tuple[int, float, bool]] = []
    for seg in split.segments:
        scores = checks.ratios(seg.values).max(axis=1)
        scores[:start] = np.nan
        rows += [(int(t), float(v), bool(v > line)) for t, v in zip(seg.timestamps, scores, strict=True)]
    return rows
