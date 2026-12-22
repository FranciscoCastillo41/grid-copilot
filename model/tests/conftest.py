"""Shared fixtures: a tiny synthetic `sensor_frame.v1` dataset written in the exact ingest layout.

    <root>/<split>/manifest.json
    <root>/<split>/features/part-00000.parquet   timestamp Datetime(ms, UTC) + Float64 tags
    <root>/<split>/labels/part-00000.parquet     timestamp Datetime(ms, UTC) + attack, attack_P1 Int8 (test)

Four correlated tags (phase-shifted, scaled sines plus small seeded noise) and one constant tag.
Train splits are normal operation and carry no labels. Test splits get step attacks on a single tag,
which break the correlation between tags and push that tag far outside its normal range.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import polars as pl
import pytest
import yaml

from grid_model.config import RunConfig, load_config

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.int64]

SCHEMA_VERSION = "sensor_frame.v1"
DATASET_VERSION = "21.03"
T0_MS = 1_600_000_000_000
PERIOD_S = 200
VARYING_TAGS = ["P1_A", "P1_B", "P1_C", "P1_D"]
CONSTANT_TAG = "P1_CONST"
ALL_TAGS = [*VARYING_TAGS, CONSTANT_TAG]

# (start, stop, tag, offset) in rows of the test split.
Attack = tuple[int, int, str, float]
DEFAULT_TEST1_ATTACKS: list[Attack] = [(400, 460, "P1_A", 8.0), (900, 960, "P1_C", 3.0)]
DEFAULT_TEST2_ATTACKS: list[Attack] = [(300, 360, "P1_B", -6.0)]


def signals(start: int, n: int, seed: int, noise: float) -> dict[str, FloatArray]:
    """Correlated tags for absolute seconds [start, start + n). Same phase everywhere, so splits join up."""
    t = np.arange(start, start + n, dtype=np.float64)
    rng = np.random.default_rng(seed)

    def wave(shift: float) -> FloatArray:
        return np.sin(2 * np.pi * (t - shift) / PERIOD_S)

    def eps() -> FloatArray:
        return noise * rng.standard_normal(n)

    return {
        "P1_A": 10.0 + 2.0 * wave(0) + eps(),
        "P1_B": 5.0 + 1.5 * wave(15) + eps(),
        "P1_C": -3.0 + 0.5 * wave(0) + 0.5 * eps(),
        "P1_D": 100.0 + 20.0 * wave(40) + 10.0 * eps(),
        CONSTANT_TAG: np.full(n, 7.0),
    }


def timestamp_series(timestamps: IntArray) -> pl.Series:
    """UTC milliseconds as the contract's timestamp column type."""
    return pl.Series("timestamp", timestamps, dtype=pl.Int64).cast(pl.Datetime("ms", "UTC"))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_split(
    root: Path,
    split: str,
    timestamps: IntArray,
    columns: dict[str, FloatArray],
    labels: dict[str, IntArray] | None = None,
    *,
    dataset_version: str = DATASET_VERSION,
    schema_version: str = SCHEMA_VERSION,
) -> Path:
    """Write one split exactly as ingest does, with real sha256/bytes in the manifest. Returns the split dir.

    NaN values in `columns` are written as Parquet nulls.
    """
    split_dir = root / split
    (split_dir / "features").mkdir(parents=True, exist_ok=True)
    feature_cols = [timestamp_series(timestamps)]
    feature_cols += [pl.Series(k, v, dtype=pl.Float64, nan_to_null=True) for k, v in columns.items()]
    pl.DataFrame(feature_cols).write_parquet(split_dir / "features" / "part-00000.parquet")
    outputs = ["features/part-00000.parquet"]
    if labels is not None:
        (split_dir / "labels").mkdir(parents=True, exist_ok=True)
        label_cols = [timestamp_series(timestamps)]
        label_cols += [pl.Series(k, v, dtype=pl.Int8) for k, v in labels.items()]
        pl.DataFrame(label_cols).write_parquet(split_dir / "labels" / "part-00000.parquet")
        outputs.append("labels/part-00000.parquet")
    manifest: dict[str, Any] = {
        "schema_version": schema_version,
        "dataset_version": dataset_version,
        "split": split,
        "source": {"path": f"{split}.csv.gz", "sha256": "0" * 64, "bytes": 0},
        "source_tz": "+09:00",
        "tags": list(columns),
        "labels": list(labels) if labels is not None else [],
        "outputs": [
            {"path": p, "sha256": _sha256(split_dir / p), "bytes": (split_dir / p).stat().st_size}
            for p in outputs
        ],
        "issues": {"rows_written": int(timestamps.shape[0]), "off_grid_steps": 0},
        "producer": "tests 0.0.0",
    }
    (split_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return split_dir


def rewrite_manifest(split_dir: Path, **changes: Any) -> None:
    """Edit top-level manifest fields in place (leaves output hashes untouched)."""
    path = split_dir / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest.update(changes)
    path.write_text(json.dumps(manifest, indent=2) + "\n")


def build_test_columns(
    start: int, n: int, seed: int, attacks: list[Attack], noise: float
) -> tuple[dict[str, FloatArray], IntArray]:
    cols = signals(start, n, seed, noise)
    label = np.zeros(n, dtype=np.int64)
    for a, b, tag, offset in attacks:
        cols[tag][a:b] += offset
        label[a:b] = 1
    return cols, label


@dataclass(frozen=True)
class SyntheticDataset:
    root: Path
    dataset_version: str
    train_splits: list[str]
    test_splits: list[str]
    attacks: dict[str, list[tuple[int, int]]] = field(default_factory=dict)


def build_dataset(
    root: Path,
    test1_attacks: list[Attack] | None = None,
    test2_attacks: list[Attack] | None = None,
) -> SyntheticDataset:
    """train1 (1500 rows), train2 (1500 rows, starts 600 s after train1 ends), test1 (1500), test2 (1200).

    Test normal noise is half the train noise, so a threshold frozen on train-tail data is not exceeded
    by chance on normal test rows; the attacks are what must trip it.
    """
    t1 = DEFAULT_TEST1_ATTACKS if test1_attacks is None else test1_attacks
    t2 = DEFAULT_TEST2_ATTACKS if test2_attacks is None else test2_attacks

    def ts(start: int, n: int) -> IntArray:
        return T0_MS + 1000 * np.arange(start, start + n, dtype=np.int64)

    write_split(root, "train1", ts(0, 1500), signals(0, 1500, seed=1, noise=0.05))
    write_split(root, "train2", ts(2100, 1500), signals(2100, 1500, seed=2, noise=0.05))
    for name, start, n, seed, attacks in [("test1", 4000, 1500, 3, t1), ("test2", 6000, 1200, 4, t2)]:
        cols, label = build_test_columns(start, n, seed, attacks, noise=0.025)
        write_split(root, name, ts(start, n), cols, {"attack": label, "attack_P1": label})
    return SyntheticDataset(
        root=root,
        dataset_version=DATASET_VERSION,
        train_splits=["train1", "train2"],
        test_splits=["test1", "test2"],
        attacks={
            "test1": [(a, b) for a, b, _, _ in t1],
            "test2": [(a, b) for a, b, _, _ in t2],
        },
    )


def model_section(kind: str) -> dict[str, Any]:
    sections: dict[str, dict[str, Any]] = {
        "zscore": {"kind": "zscore"},
        "pca": {"kind": "pca", "explained_variance": 0.99},
        "iforest": {"kind": "iforest", "n_estimators": 20, "max_samples": 64, "fit_rows": 1000},
        "cnn": {
            "kind": "cnn",
            "window": 8,
            "channels": 8,
            "kernel_size": 3,
            "layers": 2,
            "epochs": 3,
            "batch_size": 64,
            "learning_rate": 0.01,
            "train_stride": 4,
            "patience": 2,
            "threads": 1,
        },
        "subsystem": {"kind": "subsystem", "explained_variance": 0.99, "group_quantile": 0.999},
        "physics": {"kind": "physics", "lags": PHYSICS_LAGS, "pairs": PHYSICS_PAIRS},
        "drift": {
            "kind": "drift",
            "window": 60,
            "explained_variance": 0.99,
            "lags": PHYSICS_LAGS,
            "pairs": PHYSICS_PAIRS,
        },
        "graph": {
            "kind": "graph",
            "window": 8,
            "hidden": 8,
            "rounds": 2,
            "epochs": 3,
            "batch_size": 64,
            "learning_rate": 0.01,
            "train_stride": 4,
            "patience": 2,
            "threads": 1,
            "lags": PHYSICS_LAGS,
            "pairs": PHYSICS_PAIRS,
            "balance_lags": [1, 5],
            "balances": [{"target": "P1_C", "inputs": ["P1_C", "P1_A"]}],
            "devices": {"A": ["P1_A", "P1_B"], "C": ["P1_C"]},
            "links": [["A", "C"]],
            "hub_links": [],
        },
        "lstm_ae": {
            "kind": "lstm_ae",
            "window": 8,
            "hidden": 8,
            "latent": 4,
            "score": "worst_tag",
            "epochs": 3,
            "batch_size": 64,
            "learning_rate": 0.01,
            "train_stride": 4,
            "patience": 2,
            "threads": 1,
        },
        "loop": {
            "kind": "loop",
            "window": 8,
            "own_history": True,
            "ridge": 1e-4,
            "loops": [{"name": "L", "setpoints": ["P1_A"], "process": "P1_C", "outputs": ["P1_B"]}],
        },
    }
    return sections[kind]


PHYSICS_LAGS = [0, 5, 10, 15, 20]
PHYSICS_PAIRS = [{"target": "P1_B", "inputs": ["P1_A"]}, {"target": "P1_D", "inputs": ["P1_A", "P1_C"]}]


def write_config(ds: SyntheticDataset, kind: str, directory: Path, seed: int = 7) -> RunConfig:
    """Write a YAML config pointing at the synthetic root and load it back through `load_config`."""
    raw: dict[str, Any] = {
        "name": f"smoke-{kind}",
        "seed": seed,
        "dataset_version": ds.dataset_version,
        "data": {
            "root": str(ds.root),
            "train_splits": ds.train_splits,
            "test_splits": ds.test_splits,
            "val_fraction": 0.2,
            "purge_seconds": 0,
        },
        "scoring": {"smooth_seconds": 5, "target_false_alarms_per_day": 1.0},
        "model": model_section(kind),
    }
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{kind}.yaml"
    path.write_text(yaml.safe_dump(raw))
    return load_config(path)


@pytest.fixture
def dataset(tmp_path: Path) -> SyntheticDataset:
    return build_dataset(tmp_path / "hai")
