"""Export a fitted PCA pipeline as a `pca_scorer.v1` artifact (ADR 0011), for the Go alert service.

`from_pipeline` exports exactly what Phase 3 fitted (`fit_pipeline`: train splits only, train tail split off
by time with the purge gap), so the service scores full HAI data the way the evals did. `reference_rows`
writes the Python scores of one split for the service's `alerts parity` check.

PCA scoring is linear algebra, so the artifact is the numbers themselves (JSON), not an ONNX graph: the
consumer reproduces `max_t |x - recon(x)|_t / scale_t` then the causal moving average, and the parity test
holds it to the Python scores. Every float is written with `repr`, which round-trips exactly.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

from grid_model.data import Normaliser, Segment
from grid_model.models.pca import PCADetector
from grid_model.train import FittedPipeline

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


def from_pipeline(pipeline: FittedPipeline) -> dict[str, object]:
    """The artifact of a PCA pipeline fitted by `fit_pipeline`. The anchor is its train-tail threshold, the
    same number Phase 3's frozen `k` multiplies (`Anchors.threshold`)."""
    if not isinstance(pipeline.detector, PCADetector):
        raise ValueError(f"pca_scorer.v1 serves PCA only, not {pipeline.config.model.kind}")
    record = pipeline.record()
    return pca_scorer(
        all_tags=pipeline.all_tags,
        normaliser=pipeline.normaliser,
        detector=pipeline.detector,
        anchor=pipeline.threshold,
        smooth_seconds=pipeline.config.scoring.smooth_seconds,
        provenance={
            "dataset_version": pipeline.config.dataset_version,
            "source": f"fit_pipeline({pipeline.config.name}), train splits only",
            "config_hash": record["config_hash"],
            "git_sha": record["git_sha"],
            "git_dirty": record["git_dirty"],
            "train_manifests": record["train_manifests"],
            "seed": pipeline.config.seed,
            "val_fraction": pipeline.config.data.val_fraction,
            "purge_seconds": pipeline.config.data.purge_seconds,
            "fit_rows": record["fit_rows"],
            "val_rows": record["val_rows"],
        },
    )


def reference_rows(
    pipeline: FittedPipeline, segments: list[Segment], line: float
) -> list[tuple[int, float, bool]]:
    """(timestamp ms, smoothed score, alarm at `line`) per second: what `alerts parity` compares against."""
    rows: list[tuple[int, float, bool]] = []
    for seg in segments:
        scores = pipeline.score(seg)
        rows += [(int(t), float(v), bool(v > line)) for t, v in zip(seg.timestamps, scores, strict=True)]
    return rows


def write_reference(rows: list[tuple[int, float, bool]], path: Path) -> None:
    """CSV `timestamp_ms,score,alarm_frozen`; scores with `repr` so they round-trip exactly."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["timestamp_ms,score,alarm_frozen"]
    lines += [f"{t},{v!r},{int(a)}" for t, v, a in rows]
    path.write_text("\n".join(lines) + "\n")


REPO = Path(__file__).resolve().parents[3]


def alerts_config(
    dataset_version: str, artifact: Path, artifact_sha256: str, frozen: Path, split_dir: Path
) -> dict[str, object]:
    """A minimal `serve/alerts` config (paths relative to the repo root, where the service runs) that pins
    this artifact and Phase 3's frozen params and replays one split: what `alerts parity` needs."""

    def rel(p: Path) -> str:
        return str(p.resolve().relative_to(REPO))

    return {
        "dataset_version": dataset_version,
        "artifact": {"path": rel(artifact), "sha256": artifact_sha256},
        "frozen": {"path": rel(frozen), "sha256": hashlib.sha256(frozen.read_bytes()).hexdigest()},
        "store_path": f"data/alerts/hai-{dataset_version}.db",
        "plants": [
            {"id": f"hai-{split_dir.name}", "source": {"kind": "parquet", "split_dir": rel(split_dir)}}
        ],
    }


def frozen_pca_k(frozen: Path) -> float:
    """`k` of a Phase 3 frozen params file whose champion is the PCA alone (all the service can serve)."""
    data = json.loads(frozen.read_text())
    rule = data["choices"][data["champion"]]["rule"]
    if rule.get("kind") != "single" or rule.get("detector") != "pca":
        raise ValueError(f"{frozen}: champion rule {rule} is not a single PCA")
    return float(rule["k"])
