"""Loading the golden fixture, and every way a split is refused."""

import json
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from sensor_frame import ContractError, open_split
from sensor_frame.load import sha256_file
from tests.conftest import DATASET_VERSION, GOLDEN

N_TAGS = 79
N_ROWS = 600
ATTACK_SECONDS_IN_TEST1 = 192


def _edit_manifest(split_dir: Path, **changes: Any) -> None:
    path = split_dir / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest.update(changes)
    path.write_text(json.dumps(manifest))


def _rehash(split_dir: Path) -> None:
    """Make the manifest's hashes match the files again, as a careless or malicious writer would."""
    path = split_dir / "manifest.json"
    manifest = json.loads(path.read_text())
    for entry in manifest["outputs"]:
        out = split_dir / entry["path"]
        entry["sha256"] = sha256_file(out)
        entry["bytes"] = out.stat().st_size
    path.write_text(json.dumps(manifest))


# --- the golden fixture loads ------------------------------------------------------------------


@pytest.mark.parametrize(("split", "role"), [("train1", "train"), ("test1", "test")])
def test_golden_splits_load(split: str, role: str) -> None:
    frame = open_split(GOLDEN / split, DATASET_VERSION)
    assert frame.role == role
    features = frame.features()
    assert features.shape == (N_ROWS, 1 + N_TAGS)
    assert features.columns[0] == "timestamp"
    assert features["timestamp"].dtype == pl.Datetime("ms", "UTC")
    assert not any(c.lower().startswith("attack") for c in features.columns)


def test_test1_labels_line_up_with_features() -> None:
    frame = open_split(GOLDEN / "test1", DATASET_VERSION)
    labels = frame.labels()
    assert labels.columns == ["timestamp", "attack", "attack_P1", "attack_P2", "attack_P3"]
    assert labels["timestamp"].equals(frame.features()["timestamp"])
    assert labels["attack"].sum() == ATTACK_SECONDS_IN_TEST1


def test_train_labels_are_all_normal() -> None:
    # HAI 21.03 train files ship all-zero attack columns; they go to the label file like any other.
    labels = open_split(GOLDEN / "train1", DATASET_VERSION).labels()
    assert labels["attack"].sum() == 0


# --- refusals: provenance ----------------------------------------------------------------------


def test_refuses_a_split_without_a_manifest(golden_copy: Path) -> None:
    (golden_copy / "test1" / "manifest.json").unlink()
    with pytest.raises(ContractError, match="no manifest"):
        open_split(golden_copy / "test1", DATASET_VERSION)


def test_refuses_a_modified_parquet_file(golden_copy: Path) -> None:
    path = golden_copy / "test1" / "features" / "part-00000.parquet"
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 0xFF
    path.write_bytes(bytes(data))
    with pytest.raises(ContractError, match="sha256"):
        open_split(golden_copy / "test1", DATASET_VERSION)


def test_refuses_a_missing_output(golden_copy: Path) -> None:
    (golden_copy / "test1" / "labels" / "part-00000.parquet").unlink()
    with pytest.raises(ContractError, match=r"output labels/part-00000\.parquet is missing"):
        open_split(golden_copy / "test1", DATASET_VERSION)


def test_refuses_a_parquet_file_the_manifest_does_not_list(golden_copy: Path) -> None:
    split = golden_copy / "test1"
    (split / "features" / "part-00001.parquet").write_bytes(
        (split / "features" / "part-00000.parquet").read_bytes()
    )
    with pytest.raises(ContractError, match="not listed"):
        open_split(split, DATASET_VERSION)


def test_refuses_another_dataset_version() -> None:
    with pytest.raises(ContractError, match="dataset_version"):
        open_split(GOLDEN / "test1", "23.05")


def test_refuses_another_contract_major(golden_copy: Path) -> None:
    _edit_manifest(golden_copy / "test1", schema_version="sensor_frame.v2")
    with pytest.raises(ContractError, match="schema_version"):
        open_split(golden_copy / "test1", DATASET_VERSION)


def test_refuses_a_manifest_moved_to_another_split(golden_copy: Path) -> None:
    _edit_manifest(golden_copy / "test1", split="train1")
    with pytest.raises(ContractError, match="manifest is for split"):
        open_split(golden_copy / "test1", DATASET_VERSION)


def test_refuses_a_manifest_that_points_at_another_splits_files(golden_copy: Path) -> None:
    # Hashes and sizes are right, so only the path rule stops train1 from serving test1's data.
    train, test = golden_copy / "train1", golden_copy / "test1"
    stolen = test / "features" / "part-00000.parquet"
    manifest = json.loads((train / "manifest.json").read_text())
    for entry in manifest["outputs"]:
        if entry["path"].startswith("features/"):
            entry.update(
                path="features/../../test1/features/part-00000.parquet",
                sha256=sha256_file(stolen),
                bytes=stolen.stat().st_size,
            )
    (train / "manifest.json").write_text(json.dumps(manifest))
    (train / "features" / "part-00000.parquet").unlink()
    with pytest.raises(ContractError, match=r"is not features/ or labels/part-NNNNN\.parquet"):
        open_split(train, DATASET_VERSION)


def test_refuses_an_output_listed_twice(golden_copy: Path) -> None:
    split = golden_copy / "test1"
    manifest = json.loads((split / "manifest.json").read_text())
    manifest["outputs"].append(manifest["outputs"][0])
    (split / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ContractError, match="listed twice"):
        open_split(split, DATASET_VERSION)


def test_refuses_label_columns_without_label_files(golden_copy: Path) -> None:
    split = golden_copy / "test1"
    manifest = json.loads((split / "manifest.json").read_text())
    manifest["outputs"] = [e for e in manifest["outputs"] if not e["path"].startswith("labels/")]
    (split / "manifest.json").write_text(json.dumps(manifest))
    (split / "labels" / "part-00000.parquet").unlink()
    with pytest.raises(ContractError, match="label files present"):
        open_split(split, DATASET_VERSION)


# --- refusals: label leakage -------------------------------------------------------------------


def _leak_attack_into_features(split: Path) -> None:
    """Rewrite the feature file with the attack label appended as a 'sensor' column."""
    features_path = split / "features" / "part-00000.parquet"
    features = pl.read_parquet(features_path)
    attack = pl.read_parquet(split / "labels" / "part-00000.parquet")["attack"].cast(pl.Float64)
    features.with_columns(attack.alias("attack")).write_parquet(features_path)


def test_refuses_a_manifest_that_lists_a_label_as_a_tag(golden_copy: Path) -> None:
    split = golden_copy / "test1"
    _leak_attack_into_features(split)
    tags = json.loads((split / "manifest.json").read_text())["tags"]
    _edit_manifest(split, tags=[*tags, "attack"])
    _rehash(split)
    # Hashes, columns and manifest all agree, and it is still refused: a label is never a feature.
    with pytest.raises(ContractError, match="label or time columns"):
        open_split(split, DATASET_VERSION)


def test_refuses_a_feature_file_with_an_unlisted_label_column(golden_copy: Path) -> None:
    split = golden_copy / "test1"
    _leak_attack_into_features(split)
    _rehash(split)
    with pytest.raises(ContractError, match="feature columns"):
        open_split(split, DATASET_VERSION).features()


# --- refusals: time axis -----------------------------------------------------------------------


def _rewrite_features(split: Path, frame: pl.DataFrame) -> None:
    frame.write_parquet(split / "features" / "part-00000.parquet")
    _rehash(split)


def _golden_features(split: Path) -> pl.DataFrame:
    return pl.read_parquet(split / "features" / "part-00000.parquet")


def test_refuses_backwards_timestamps(golden_copy: Path) -> None:
    split = golden_copy / "train1"
    features = _golden_features(split)
    _rewrite_features(split, pl.concat([features.slice(1, 1), features.slice(0, 1), features.slice(2)]))
    with pytest.raises(ContractError, match="strictly increasing"):
        open_split(split, DATASET_VERSION).features()


def test_refuses_duplicate_timestamps(golden_copy: Path) -> None:
    split = golden_copy / "train1"
    features = _golden_features(split)
    _rewrite_features(split, pl.concat([features.slice(0, 1), features.slice(0, 599)]))
    with pytest.raises(ContractError, match="strictly increasing"):
        open_split(split, DATASET_VERSION).features()


def test_refuses_null_timestamps(golden_copy: Path) -> None:
    split = golden_copy / "train1"
    features = _golden_features(split)
    nulled = features.with_columns(
        pl.when(pl.int_range(pl.len()) == 5).then(None).otherwise(pl.col("timestamp")).alias("timestamp")
    )
    _rewrite_features(split, nulled)
    with pytest.raises(ContractError, match="null timestamps"):
        open_split(split, DATASET_VERSION).features()


def test_refuses_off_grid_steps_the_manifest_does_not_count(golden_copy: Path) -> None:
    split = golden_copy / "train1"
    features = _golden_features(split)
    shifted = features.with_columns(
        pl.when(pl.int_range(pl.len()) >= 300)
        .then(pl.col("timestamp") + pl.duration(milliseconds=500))
        .otherwise(pl.col("timestamp"))
        .alias("timestamp")
    )
    _rewrite_features(split, shifted)
    with pytest.raises(ContractError, match="1 off-grid steps, manifest says 0"):
        open_split(split, DATASET_VERSION).features()


def test_accepts_off_grid_steps_the_manifest_counts(golden_copy: Path) -> None:
    # Ingest keeps off-grid rows and counts them (policy `flag`); the consumer must accept what it writes.
    split = golden_copy / "train1"
    features = _golden_features(split)
    shifted = features.with_columns(
        pl.when(pl.int_range(pl.len()) >= 300)
        .then(pl.col("timestamp") + pl.duration(milliseconds=500))
        .otherwise(pl.col("timestamp"))
        .alias("timestamp")
    )
    _rewrite_features(split, shifted)
    manifest = json.loads((split / "manifest.json").read_text())
    manifest["issues"]["off_grid_steps"] = 1
    (split / "manifest.json").write_text(json.dumps(manifest))
    assert open_split(split, DATASET_VERSION).features().height == 600


def test_refuses_naive_timestamps(golden_copy: Path) -> None:
    split = golden_copy / "train1"
    features = pl.read_parquet(split / "features" / "part-00000.parquet")
    _rewrite_features(split, features.with_columns(pl.col("timestamp").dt.replace_time_zone(None)))
    with pytest.raises(ContractError, match="wrong type"):
        open_split(split, DATASET_VERSION).features()


def test_refuses_a_row_count_the_manifest_does_not_state(golden_copy: Path) -> None:
    split = golden_copy / "train1"
    _rewrite_features(split, _golden_features(split).head(N_ROWS - 1))
    with pytest.raises(ContractError, match="599 feature rows, manifest says 600"):
        open_split(split, DATASET_VERSION).features()


# --- refusals: label contents ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("attack", "message"),
    [
        (pl.lit(2, pl.Int8), r"label attack has values \[2\], expected 0/1"),
        (pl.col("attack").cast(pl.Int64), "label columns with the wrong type"),
    ],
)
def test_refuses_bad_label_values_and_types(golden_copy: Path, attack: pl.Expr, message: str) -> None:
    split = golden_copy / "test1"
    path = split / "labels" / "part-00000.parquet"
    pl.read_parquet(path).with_columns(attack.alias("attack")).write_parquet(path)
    _rehash(split)
    with pytest.raises(ContractError, match=message):
        open_split(split, DATASET_VERSION).labels()
