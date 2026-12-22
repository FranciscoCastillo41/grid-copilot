"""Load `sensor_frame.v1` splits through the shared contract package, and split by time.

`sensor_frame.open_split` verifies the manifest (contract and dataset version, every output hash, no unlisted
file) and the time axis; this module adds what the detectors need on top: no null or non-finite values, and
contiguous 1 Hz segments that windows never cross.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

import numpy as np
import numpy.typing as npt
import polars as pl
from sensor_frame import ContractError, Manifest, open_split, time_holdout
from sensor_frame.contract import STEP_MS, TIMESTAMP

# HAI 21.03 calls the overall label `attack`, 22.04 `Attack`, and 23.05 label files `label` (any case here).
LABEL_COLUMNS = ("attack", "label")

# HAI releases whose test labels this project has already read. Any other release waits for its one-shot exam
# (ADR 0009 item 7), which alone may score its test files. Add it here in the commit that adds its lock.
RELEASES_READ = ("21.03", "22.04", "23.05")

log = logging.getLogger(__name__)

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.int64]


@dataclass(frozen=True)
class Segment:
    """A contiguous 1 Hz run of rows: no gaps, no duplicates. Windows never cross a segment edge."""

    split: str
    timestamps: IntArray  # (T,) UTC ms, strictly +1000 per row
    values: FloatArray  # (T, N) in `tags` order
    labels: IntArray | None  # (T,) 0/1, None for unlabelled splits or when labels were not requested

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


def refuse_unread_release(dataset_version: str) -> None:
    """Stop a run that would score the test files of a release still waiting for its exam."""
    if dataset_version not in RELEASES_READ:
        raise ValueError(
            f"HAI {dataset_version} waits for its one-shot exam: only its exam in `evals` may score it"
        )


def label_column(manifest: Manifest) -> str | None:
    """The overall attack label of a split, or None if it has none."""
    return next((c for c in manifest.labels if c.lower() in LABEL_COLUMNS), None)


def read_labels(root: Path, split: str, dataset_version: str) -> IntArray:
    """The overall 0/1 attack label of a split, row for row with its features. For scoring only."""
    frame = open_split(root / split, dataset_version)
    column = label_column(frame.manifest)
    if column is None:
        raise ContractError(f"{split}: no {' or '.join(LABEL_COLUMNS)} label column")
    labels = frame.labels()[column]
    if labels.null_count():
        raise ContractError(f"{split}: null labels")
    return labels.cast(pl.Int64).to_numpy()


def contiguous_runs(timestamps: IntArray) -> list[tuple[int, int]]:
    """Half-open [start, stop) index ranges where each step is exactly 1 s.

    Raises on duplicate or out-of-order timestamps: ingest drops those, so seeing one here is a bug upstream.
    """
    if timestamps.shape[0] == 0:
        return []
    steps = np.diff(timestamps)
    if np.any(steps <= 0):
        raise ContractError("timestamps are not strictly increasing")
    breaks = np.flatnonzero(steps != STEP_MS) + 1
    edges = [0, *breaks.tolist(), int(timestamps.shape[0])]
    return list(pairwise(edges))


def load_split(root: Path, split: str, dataset_version: str, *, labels: bool = True) -> Split:
    """Load one split. Null sensor values are refused (v1 has no fill policy; see ADR 0004).

    `labels=False` reads features only, so a caller can score a split without its answers in memory.
    """
    frame = open_split(root / split, dataset_version)
    manifest_hash = hashlib.sha256((root / split / "manifest.json").read_bytes()).hexdigest()
    features = frame.features()
    timestamps = features[TIMESTAMP].cast(pl.Int64).to_numpy()
    values = features.select(frame.manifest.tags).to_numpy().astype(np.float64)
    if not np.isfinite(values).all():
        raise ContractError(f"{split}: null or non-finite sensor values; no fill policy in v1")

    label_values: IntArray | None = None
    if labels and label_column(frame.manifest) is not None:
        label_values = read_labels(root, split, dataset_version)

    segments = [
        Segment(split, timestamps[a:b], values[a:b], None if label_values is None else label_values[a:b])
        for a, b in contiguous_runs(timestamps)
    ]
    log.info("loaded split=%s rows=%d segments=%d", split, len(timestamps), len(segments))
    return Split(split, frame.manifest, manifest_hash, list(frame.manifest.tags), segments)


def time_split(
    segments: list[Segment], val_fraction: float, purge_s: int
) -> tuple[list[Segment], list[Segment]]:
    """Hold out the last `val_fraction` of rows **by time** for validation, using the shared
    `sensor_frame.time_holdout`: fit rows in the `purge_s` seconds before validation are dropped, so every fit
    row is more than `purge_s` seconds earlier than every validation row.
    """
    ordered = sorted(segments, key=lambda s: int(s.timestamps[0]))
    stamps = np.concatenate([s.timestamps for s in ordered]) if ordered else np.array([], dtype=np.int64)
    frame = pl.DataFrame({TIMESTAMP: pl.Series(stamps, dtype=pl.Int64).cast(pl.Datetime("ms", "UTC"))})
    fit_frame, val_frame = time_holdout(frame, val_fraction, purge_s=purge_s)
    last_fit = int(fit_frame[TIMESTAMP].cast(pl.Int64).max())  # pyright: ignore[reportArgumentType]
    first_val = int(val_frame[TIMESTAMP].cast(pl.Int64).min())  # pyright: ignore[reportArgumentType]
    fit: list[Segment] = []
    val: list[Segment] = []
    for seg in ordered:
        n_fit = int(np.searchsorted(seg.timestamps, last_fit, side="right"))
        val_start = int(np.searchsorted(seg.timestamps, first_val, side="left"))
        if n_fit:
            fit.append(seg.slice(0, n_fit))
        if val_start < len(seg):
            val.append(seg.slice(val_start, len(seg)))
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
