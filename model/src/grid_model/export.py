"""Export a fitted PCA pipeline as a `pca_scorer.v1` artifact (ADR 0011), for the Go alert service.

PCA scoring is linear algebra, so the artifact is the numbers themselves (JSON), not an ONNX graph: the
consumer reproduces `max_t |x - recon(x)|_t / scale_t` then the causal moving average, and the parity test
holds it to the Python scores. Every float is written with `repr`, which round-trips exactly.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

from grid_model.data import Normaliser
from grid_model.models.pca import PCADetector

SCHEMA_VERSION = "pca_scorer.v1"
CONTRACT_VERSION = "1.0.0"


def pca_scorer(
    *,
    all_tags: list[str],
    normaliser: Normaliser,
    detector: PCADetector,
    anchor: float,
    smooth_seconds: int,
    provenance: dict[str, object],
) -> dict[str, object]:
    """The artifact as a JSON-ready dict. `anchor` is the stable 1 false-alarm/day line on the train tail."""
    if detector.scale is None:
        raise ValueError("fit the detector before exporting it")
    missing = [t for t in normaliser.tags if t not in all_tags]
    if missing:
        raise ValueError(f"normaliser tags not in the input tags: {missing}")
    components = np.asarray(detector.pca.components_, dtype=np.float64)
    if getattr(detector.pca, "whiten", False):
        raise ValueError("whitened PCA is not supported by pca_scorer.v1")
    return {
        "schema_version": SCHEMA_VERSION,
        "contract_version": CONTRACT_VERSION,
        "detector": "pca",
        "input_tags": list(all_tags),
        "tags": list(normaliser.tags),
        "normaliser": {"mean": normaliser.mean.tolist(), "std": normaliser.std.tolist()},
        "pca": {
            "mean": np.asarray(detector.pca.mean_, dtype=np.float64).tolist(),
            "components": components.tolist(),
        },
        "residual_scale": detector.scale.tolist(),
        "smooth_seconds": smooth_seconds,
        "anchor": anchor,
        "provenance": provenance,
    }


def write(artifact: dict[str, object], path: Path) -> str:
    """Write the artifact and return its sha256 (what the service's config pins)."""
    text = json.dumps(artifact, indent=1) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()
