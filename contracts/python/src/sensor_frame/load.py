"""Open a `sensor_frame.v1` split and refuse it unless it is exactly what its manifest promises.

A split on disk, as `ingest/` writes it:

    <split>/manifest.json
    <split>/features/part-*.parquet   timestamp (UTC ms, non-null) + one Float64 column per tag
    <split>/labels/part-*.parquet     timestamp + attack, attack_P1.. as Int8 (absent if the split has none)

Features and labels are separate files. `SensorFrame.features()` never touches the label files;
labels are read only by an explicit `SensorFrame.labels()` call, which scoring code makes and
training code does not.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

import polars as pl
from pydantic import BaseModel, ConfigDict, ValidationError

from sensor_frame.contract import (
    FEATURES_DIR,
    LABEL_VALUES,
    LABELS_DIR,
    SCHEMA_VERSION,
    STEP_MS,
    TIMESTAMP,
    Role,
    is_forbidden_feature_name,
    role_of,
)

TIMESTAMP_DTYPE = pl.Datetime("ms", "UTC")
# Same pattern as `outputs[].path` in manifest.schema.json. A manifest may name only files in its own split
# directory; otherwise `train1` could point at `../test1/...` and serve test data as training data.
OUTPUT_PATH = re.compile(r"(features|labels)/part-[0-9]{5}\.parquet")


class ContractError(ValueError):
    """The data on disk breaks `sensor_frame.v1` or does not match its manifest."""


class FileEntry(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    path: str
    sha256: str
    bytes: int


class Issues(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    rows_written: int
    off_grid_steps: int


class Manifest(BaseModel):
    """The manifest fields a consumer relies on. Unknown fields are ignored, so a minor (additive)
    contract bump does not break this reader."""

    model_config = ConfigDict(extra="ignore", frozen=True)
    schema_version: str
    dataset_version: str
    split: str
    tags: list[str]
    labels: list[str]
    outputs: list[FileEntry]
    issues: Issues


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_manifest(split_dir: Path, dataset_version: str) -> Manifest:
    """Read and verify a split's manifest: contract version, dataset version, every output hash,
    and no Parquet file on disk that the manifest does not list."""
    path = split_dir / "manifest.json"
    if not path.is_file():
        raise ContractError(f"{split_dir}: no manifest.json; refusing data without a manifest")
    try:
        manifest = Manifest.model_validate(json.loads(path.read_bytes()))
    except (json.JSONDecodeError, ValidationError) as e:
        raise ContractError(f"{path}: not a sensor_frame manifest: {e}") from e
    if manifest.schema_version != SCHEMA_VERSION:
        raise ContractError(
            f"{path}: schema_version {manifest.schema_version!r}, expected {SCHEMA_VERSION!r}"
        )
    if manifest.dataset_version != dataset_version:
        raise ContractError(
            f"{path}: dataset_version {manifest.dataset_version!r}, expected {dataset_version!r}"
        )
    if manifest.split != split_dir.name:
        raise ContractError(
            f"{path}: manifest is for split {manifest.split!r}, directory is {split_dir.name!r}"
        )
    leaked = [t for t in manifest.tags if is_forbidden_feature_name(t)]
    if leaked:
        raise ContractError(f"{path}: label or time columns listed as feature tags: {leaked}")
    paths = [e.path for e in manifest.outputs]
    if len(set(paths)) != len(paths):
        raise ContractError(f"{path}: an output is listed twice")
    for entry in manifest.outputs:
        if not OUTPUT_PATH.fullmatch(entry.path):
            raise ContractError(
                f"{path}: output path {entry.path!r} is not features/ or labels/part-NNNNN.parquet"
            )
        out = split_dir / entry.path
        if not out.is_file():
            raise ContractError(f"{path}: output {entry.path} is missing")
        if out.stat().st_size != entry.bytes or sha256_file(out) != entry.sha256:
            raise ContractError(f"{path}: output {entry.path} does not match its size and sha256")
    listed = {e.path for e in manifest.outputs}
    for kind in (FEATURES_DIR, LABELS_DIR):
        unlisted = sorted(
            f"{kind}/{f.name}"
            for f in (split_dir / kind).glob("*.parquet")
            if f"{kind}/{f.name}" not in listed
        )
        if unlisted:
            raise ContractError(f"{path}: {unlisted} not listed in the manifest")
    has_label_files = any(p.startswith(f"{LABELS_DIR}/") for p in paths)
    if bool(manifest.labels) != has_label_files:
        raise ContractError(
            f"{path}: label columns {manifest.labels} but label files present: {has_label_files}"
        )
    return manifest


@dataclass(frozen=True)
class SensorFrame:
    """One verified split. Build it with `open_split`."""

    split_dir: Path
    manifest: Manifest

    @property
    def name(self) -> str:
        return self.manifest.split

    @property
    def role(self) -> Role:
        return role_of(self.manifest.split)

    def _files(self, kind: str) -> list[Path]:
        return sorted(self.split_dir / e.path for e in self.manifest.outputs if e.path.startswith(f"{kind}/"))

    def features(self) -> pl.DataFrame:
        """`timestamp` then every tag, in manifest order. Contains no label column, by contract."""
        files = self._files(FEATURES_DIR)
        if not files:
            raise ContractError(f"{self.name}: manifest lists no feature files")
        frame = pl.read_parquet(files)
        expected = [TIMESTAMP, *self.manifest.tags]
        if frame.columns != expected:
            raise ContractError(f"{self.name}: feature columns {frame.columns} != manifest {expected}")
        bad_types = {
            name: str(dtype)
            for name, dtype in frame.schema.items()
            if dtype != (TIMESTAMP_DTYPE if name == TIMESTAMP else pl.Float64)
        }
        if bad_types:
            raise ContractError(f"{self.name}: feature columns with the wrong type: {bad_types}")
        if frame.height != self.manifest.issues.rows_written:
            raise ContractError(
                f"{self.name}: {frame.height} feature rows, manifest says {self.manifest.issues.rows_written}"
            )
        off_grid = _check_time_axis(self.name, frame[TIMESTAMP])
        if off_grid != self.manifest.issues.off_grid_steps:
            raise ContractError(
                f"{self.name}: {off_grid} off-grid steps, manifest says {self.manifest.issues.off_grid_steps}"
            )
        return frame

    def labels(self) -> pl.DataFrame:
        """`timestamp` then every label column, row for row with `features()`. For scoring only:
        never pass this frame, or anything derived from it, to fitting or threshold selection on
        test data."""
        files = self._files(LABELS_DIR)
        if not self.manifest.labels or not files:
            raise ContractError(f"{self.name}: split has no labels")
        frame = pl.read_parquet(files)
        expected = [TIMESTAMP, *self.manifest.labels]
        if frame.columns != expected:
            raise ContractError(f"{self.name}: label columns {frame.columns} != manifest {expected}")
        bad_types = {
            name: str(dtype)
            for name, dtype in frame.schema.items()
            if dtype != (TIMESTAMP_DTYPE if name == TIMESTAMP else pl.Int8)
        }
        if bad_types:
            raise ContractError(f"{self.name}: label columns with the wrong type: {bad_types}")
        _check_time_axis(self.name, frame[TIMESTAMP])
        # The feature timestamps are re-read rather than re-checked: equality with label timestamps that just
        # passed the same checks is enough.
        features_ts = pl.read_parquet(self._files(FEATURES_DIR), columns=[TIMESTAMP])[TIMESTAMP]
        if not frame[TIMESTAMP].equals(features_ts):
            raise ContractError(f"{self.name}: label timestamps do not match feature timestamps")
        for column in self.manifest.labels:
            values = set(frame[column].drop_nulls().unique().to_list())
            if not values <= LABEL_VALUES:
                raise ContractError(f"{self.name}: label {column} has values {sorted(values)}, expected 0/1")
        return frame


def _check_time_axis(split: str, timestamps: pl.Series) -> int:
    """Refuse null, duplicate or backwards timestamps. Return the number of steps that are not a whole
    number of seconds: ingest keeps those rows and counts them, so the caller compares with the manifest."""
    if timestamps.null_count():
        raise ContractError(f"{split}: null timestamps")
    steps = timestamps.cast(pl.Int64).diff().drop_nulls()
    if (steps <= 0).any():
        raise ContractError(f"{split}: timestamps are not strictly increasing")
    return int((steps % STEP_MS != 0).sum())


def open_split(split_dir: Path, dataset_version: str) -> SensorFrame:
    """Verify a split's manifest and hashes and return a handle to it. Reads no Parquet yet."""
    return SensorFrame(split_dir, read_manifest(split_dir, dataset_version))
