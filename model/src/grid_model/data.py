"""Load `sensor_frame.v1` splits, refuse anything without a valid manifest, and split by time.

A split on disk (written by `ingest/`):

    <root>/<split>/manifest.json
    <root>/<split>/features/part-*.parquet   timestamp (UTC ms) + tags as Float64
    <root>/<split>/labels/part-*.parquet     timestamp + attack, attack_P1.. as Int8 (test splits only)
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

import numpy as np
import numpy.typing as npt
import polars as pl
from pydantic import BaseModel, ConfigDict

SCHEMA_VERSION = "sensor_frame.v1"
STEP_MS = 1000
LABEL_COLUMN = "attack"

log = logging.getLogger(__name__)

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.int64]


class ManifestError(ValueError):
    """The data on disk does not match what its manifest promises."""


class _FileEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")
    path: str
    sha256: str
    bytes: int


class Manifest(BaseModel):
    """The fields of the ingest manifest this phase relies on."""

    model_config = ConfigDict(extra="ignore")
    schema_version: str
    dataset_version: str
    split: str
    tags: list[str]
    labels: list[str]
    outputs: list[_FileEntry]


@dataclass(frozen=True)
class Segment:
    """A contiguous 1 Hz run of rows: no gaps, no duplicates. Windows never cross a segment edge."""

    split: str
    timestamps: IntArray  # (T,) UTC ms, strictly +1000 per row
    values: FloatArray  # (T, N) in `tags` order
    labels: IntArray | None  # (T,) 0/1, None for unlabelled splits

    def __len__(self) -> int:
        return int(self.timestamps.shape[0])

    def slice(self, start: int, stop: int) -> Segment:
        labels = None if self.labels is None else self.labels[start:stop]
        return Segment(self.split, self.timestamps[start:stop], self.values[start:stop], labels)


@dataclass(frozen=True)
class Split:
    name: str
    manifest: Manifest
    manifest_sha256: str
    tags: list[str]
    segments: list[Segment]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_manifest(split_dir: Path, dataset_version: str) -> tuple[Manifest, str]:
    """Read and verify a manifest: contract version, dataset version and every output hash."""
    path = split_dir / "manifest.json"
    if not path.is_file():
        raise ManifestError(f"{split_dir}: no manifest.json; refusing data without a manifest")
    text = path.read_bytes()
    manifest = Manifest.model_validate(json.loads(text))
    if manifest.schema_version != SCHEMA_VERSION:
        raise ManifestError(
            f"{path}: schema_version {manifest.schema_version!r}, expected {SCHEMA_VERSION!r}"
        )
    if manifest.dataset_version != dataset_version:
        raise ManifestError(
            f"{path}: dataset_version {manifest.dataset_version!r}, expected {dataset_version!r}"
        )
    for entry in manifest.outputs:
        out = split_dir / entry.path
        if not out.is_file():
            raise ManifestError(f"{path}: output {entry.path} is missing")
        if _sha256(out) != entry.sha256:
            raise ManifestError(f"{path}: output {entry.path} does not match its sha256")
    for kind in ("features", "labels"):
        listed = {e.path for e in manifest.outputs if e.path.startswith(f"{kind}/")}
        on_disk = {f"{kind}/{f.name}" for f in (split_dir / kind).glob("*.parquet")}
        if on_disk - listed:
            raise ManifestError(f"{path}: {sorted(on_disk - listed)} not listed in the manifest")
    return manifest, hashlib.sha256(text).hexdigest()


def _outputs(split_dir: Path, manifest: Manifest, kind: str) -> list[Path]:
    """The verified files of one kind (`features` or `labels`), exactly as the manifest lists them."""
    return sorted(split_dir / e.path for e in manifest.outputs if e.path.startswith(f"{kind}/"))


def contiguous_runs(timestamps: IntArray) -> list[tuple[int, int]]:
    """Half-open [start, stop) index ranges where each step is exactly 1 s.

    Raises on duplicate or out-of-order timestamps: ingest drops those, so seeing one here is a bug upstream.
    """
    if timestamps.shape[0] == 0:
        return []
    steps = np.diff(timestamps)
    if np.any(steps <= 0):
        raise ManifestError("timestamps are not strictly increasing")
    breaks = np.flatnonzero(steps != STEP_MS) + 1
    edges = [0, *breaks.tolist(), int(timestamps.shape[0])]
    return list(pairwise(edges))


def load_split(root: Path, split: str, dataset_version: str) -> Split:
    """Load one split. Null sensor values are refused (v1 has no fill policy; see ADR 0004)."""
    split_dir = root / split
    manifest, manifest_hash = read_manifest(split_dir, dataset_version)
    feature_files = _outputs(split_dir, manifest, "features")
    if not feature_files:
        raise ManifestError(f"{split}: manifest lists no feature files")
    features = pl.read_parquet(feature_files).sort("timestamp")
    missing = [t for t in manifest.tags if t not in features.columns]
    if missing:
        raise ManifestError(f"{split}: tags in manifest but not in features: {missing}")
    timestamps = features["timestamp"].cast(pl.Int64).to_numpy()
    values = features.select(manifest.tags).cast(pl.Float64).to_numpy()
    if not np.isfinite(values).all():
        raise ManifestError(f"{split}: null or non-finite sensor values; no fill policy in v1")

    labels: IntArray | None = None
    if LABEL_COLUMN in manifest.labels:
        label_files = _outputs(split_dir, manifest, "labels")
        if not label_files:
            raise ManifestError(f"{split}: manifest lists label {LABEL_COLUMN!r} but no label files")
        label_frame = pl.read_parquet(label_files).sort("timestamp")
        if not np.array_equal(label_frame["timestamp"].cast(pl.Int64).to_numpy(), timestamps):
            raise ManifestError(f"{split}: label timestamps do not match feature timestamps")
        labels = label_frame[LABEL_COLUMN].cast(pl.Int64).to_numpy()

    segments = [
        Segment(
            split,
            timestamps[a:b],
            values[a:b],
            None if labels is None else labels[a:b],
        )
        for a, b in contiguous_runs(timestamps)
    ]
    log.info("loaded split=%s rows=%d segments=%d", split, len(timestamps), len(segments))
    return Split(split, manifest, manifest_hash, list(manifest.tags), segments)


def time_split(segments: list[Segment], val_fraction: float) -> tuple[list[Segment], list[Segment]]:
    """Hold out the last `val_fraction` of rows **by time** for validation; the rest is for fitting.

    Every fit row is earlier than every validation row, so no future information reaches fitting.
    """
    ordered = sorted(segments, key=lambda s: int(s.timestamps[0]))
    for prev, nxt in pairwise(ordered):
        if prev.timestamps[-1] >= nxt.timestamps[0]:
            raise ManifestError(f"segments overlap in time: {prev.split} and {nxt.split}")
    total = sum(len(s) for s in ordered)
    n_val = round(total * val_fraction)
    if n_val == 0 or n_val == total:
        raise ValueError(f"val_fraction={val_fraction} leaves an empty fit or validation set ({total} rows)")
    cut = total - n_val  # global row index where validation starts
    fit: list[Segment] = []
    val: list[Segment] = []
    seen = 0
    for seg in ordered:
        n = len(seg)
        local = cut - seen
        if local >= n:
            fit.append(seg)
        elif local <= 0:
            val.append(seg)
        else:
            fit.append(seg.slice(0, local))
            val.append(seg.slice(local, n))
        seen += n
    return fit, val


def varying_tags(fit: list[Segment], tags: list[str]) -> list[str]:
    """Tags not constant on the fit data. Constant tags carry no learnable signal and break z-scores."""
    stacked = np.concatenate([s.values for s in fit])
    keep = np.ptp(stacked, axis=0) > 0
    dropped = [t for t, k in zip(tags, keep, strict=True) if not k]
    if dropped:
        log.info("dropping %d tags constant on fit data: %s", len(dropped), dropped)
    return [t for t, k in zip(tags, keep, strict=True) if k]


def select(segment: Segment, all_tags: list[str], keep: list[str]) -> Segment:
    idx = [all_tags.index(t) for t in keep]
    return Segment(segment.split, segment.timestamps, segment.values[:, idx], segment.labels)


@dataclass(frozen=True)
class Normaliser:
    """Per-tag mean/std fitted on fit data only, shipped with the model."""

    tags: list[str]
    mean: FloatArray
    std: FloatArray

    @staticmethod
    def fit(fit: list[Segment], tags: list[str]) -> Normaliser:
        stacked = np.concatenate([s.values for s in fit])
        std = stacked.std(axis=0)
        if np.any(std == 0):
            raise ValueError("constant tag reached the normaliser; filter with varying_tags first")
        return Normaliser(tags, stacked.mean(axis=0), std)

    def transform(self, values: FloatArray) -> FloatArray:
        return (values - self.mean) / self.std

    def to_json(self) -> dict[str, list[float] | list[str]]:
        return {"tags": self.tags, "mean": self.mean.tolist(), "std": self.std.tolist()}
