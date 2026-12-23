from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from conftest import (
    DEFAULT_TEST1_ATTACKS,
    T0_MS,
    VARYING_TAGS,
    Attack,
    SyntheticDataset,
    build_dataset,
    signals,
    write_config,
    write_split,
)

import grid_model.config as config_module
import grid_model.train as train_module
from grid_model.config import REPO_ROOT, load_config
from grid_model.data import Normaliser as _Normaliser
from grid_model.data import Split, load_split, read_labels, select, time_split, varying_tags
from grid_model.scoring import runs
from grid_model.train import RunResult, run

ALL_KINDS = ["zscore", "pca", "iforest", "cnn", "graph", "lstm_ae", "loop"]
ARTIFACTS = ["run.json", "test_scores.parquet", "config.resolved.json"]


FIXED_START = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


def _run(ds: SyntheticDataset, kind: str, tmp_path: Path, seed: int = 7) -> RunResult:
    config = write_config(ds, kind, tmp_path / "configs", seed=seed)
    return run(config, tmp_path / f"artifacts-{kind}", started_at=FIXED_START)


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_run_writes_all_artifacts(dataset: SyntheticDataset, tmp_path: Path, kind: str) -> None:
    result = _run(dataset, kind, tmp_path)
    for name in ARTIFACTS:
        assert (result.out_dir / name).is_file(), name
    assert result.out_dir.name == result.run_id

    record = json.loads((result.out_dir / "run.json").read_text())
    assert record["dataset_version"] == dataset.dataset_version
    assert record["seed"] == 7
    assert record["tags_used"] == VARYING_TAGS
    assert record["tags_dropped_constant"] == ["P1_CONST"]
    assert set(record["manifests"]) == {"train1", "train2", "test1", "test2"}
    assert all(len(h) == 64 for h in record["manifests"].values())
    assert record["fit_rows"] + record["val_rows"] == 3000
    assert record["val_rows"] == 600
    assert record["threshold"]["value"] == result.threshold
    assert record["threshold"]["val_false_alarm_events"] == result.val_false_alarm_events
    assert {"python", "numpy", "polars", "scikit-learn", "torch"} <= set(record["versions"])

    resolved = json.loads((result.out_dir / "config.resolved.json").read_text())
    assert resolved["model"]["kind"] == kind
    assert resolved["seed"] == 7

    scores = pl.read_parquet(result.out_dir / "test_scores.parquet")
    assert scores.columns == ["split", "timestamp", "score", "alarm"]
    assert scores.height == 1500 + 1200
    assert set(scores["split"].unique()) == {"test1", "test2"}


def _with_labels(ds: SyntheticDataset, result: RunResult) -> pl.DataFrame:
    scores = pl.read_parquet(result.out_dir / "test_scores.parquet")
    labels = [read_labels(ds.root, split, ds.dataset_version) for split in ds.test_splits]
    return scores.with_columns(attack=pl.Series(np.concatenate(labels)))


@pytest.mark.parametrize("kind", ["zscore", "pca"])
def test_baselines_detect_every_attack_with_zero_false_alarms(
    dataset: SyntheticDataset, tmp_path: Path, kind: str
) -> None:
    result = _run(dataset, kind, tmp_path)
    scores = _with_labels(dataset, result)
    alarm, attack = scores["alarm"].to_numpy(), scores["attack"].to_numpy() == 1
    attacks = runs(attack)
    assert len(attacks) == 3
    assert all(alarm[a : a + 6].any() for a, _ in attacks)  # within the 5 s smoothing window
    assert all(attack[a:b].any() for a, b in runs(alarm))
    assert result.val_false_alarm_events == 0


def test_alarms_in_artifact_fall_inside_attacks(dataset: SyntheticDataset, tmp_path: Path) -> None:
    result = _run(dataset, "zscore", tmp_path)
    scores = _with_labels(dataset, result)
    alarms = scores.filter(pl.col("alarm"))
    assert alarms.height > 0
    # The trailing average smears an alarm at most smooth_seconds - 1 = 4 s past the end of an attack.
    assert alarms.filter(pl.col("attack") == 0).height <= 3 * 4
    assert alarms.filter(pl.col("attack") == 1).height >= 3 * 50
    assert float(alarms["score"].to_numpy().min()) > result.threshold


def test_threshold_is_frozen_before_test_splits_are_loaded(
    dataset: SyntheticDataset, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    real = train_module.load_split

    def recording(root: Path, split: str, dataset_version: str, *, labels: bool = True) -> Split:
        calls.append(split)
        return real(root, split, dataset_version, labels=labels)

    monkeypatch.setattr(train_module, "load_split", recording)
    _run(dataset, "zscore", tmp_path)
    assert calls == ["train1", "train2", "test1", "test2"]
    last_train = max(calls.index(s) for s in dataset.train_splits)
    first_test = min(calls.index(s) for s in dataset.test_splits)
    assert last_train < first_test


def test_threshold_and_fit_do_not_depend_on_test_data(tmp_path: Path) -> None:
    """Different test splits (different attacks) must leave the frozen threshold and fit untouched."""
    other: list[Attack] = [(100, 200, "P1_D", 90.0), (1000, 1100, "P1_B", -9.0)]
    results: list[RunResult] = []
    records: list[dict[str, object]] = []
    for i, t1 in enumerate([DEFAULT_TEST1_ATTACKS, other]):
        ds = build_dataset(tmp_path / f"hai{i}", test1_attacks=t1)
        r = _run(ds, "pca", tmp_path / f"w{i}")
        results.append(r)
        records.append(json.loads((r.out_dir / "run.json").read_text()))
    assert results[0].threshold == results[1].threshold
    assert records[0]["normaliser"] == records[1]["normaliser"]
    assert records[0]["model"] == records[1]["model"]
    scores = [pl.read_parquet(r.out_dir / "test_scores.parquet") for r in results]
    assert not scores[0].equals(scores[1])


def test_normaliser_in_run_record_is_fitted_on_fit_rows_only(
    dataset: SyntheticDataset, tmp_path: Path
) -> None:
    result = _run(dataset, "zscore", tmp_path)
    record = json.loads((result.out_dir / "run.json").read_text())
    train = [load_split(dataset.root, s, dataset.dataset_version) for s in dataset.train_splits]
    segs = [seg for s in train for seg in s.segments]
    fit_raw, val_raw = time_split(segs, 0.2, 0)
    tags = varying_tags(fit_raw, train[0].tags)
    fit = [select(s, train[0].tags, tags) for s in fit_raw]
    expected = _Normaliser.fit(fit, tags)
    np.testing.assert_allclose(record["normaliser"]["mean"], expected.mean)
    np.testing.assert_allclose(record["normaliser"]["std"], expected.std)
    all_rows = np.concatenate([select(s, train[0].tags, tags).values for s in segs])
    assert not np.allclose(record["normaliser"]["mean"], all_rows.mean(axis=0), rtol=0, atol=1e-12)
    assert record["fit_rows"] == sum(len(s) for s in fit)
    assert record["val_rows"] == sum(len(s) for s in val_raw)


def test_cnn_runs_are_deterministic_for_a_seed(dataset: SyntheticDataset, tmp_path: Path) -> None:
    a = _run(dataset, "cnn", tmp_path / "a")
    b = _run(dataset, "cnn", tmp_path / "b")
    assert a.config_id == b.config_id
    assert a.threshold == b.threshold
    sa = pl.read_parquet(a.out_dir / "test_scores.parquet")
    sb = pl.read_parquet(b.out_dir / "test_scores.parquet")
    assert sa.equals(sb)  # bit-identical scores, NaN warm-up included
    ra = json.loads((a.out_dir / "run.json").read_text())
    rb = json.loads((b.out_dir / "run.json").read_text())
    assert ra["model"] == rb["model"]  # includes the per-epoch loss curve


def test_cnn_seed_changes_the_model(dataset: SyntheticDataset, tmp_path: Path) -> None:
    a = _run(dataset, "cnn", tmp_path / "a", seed=7)
    b = _run(dataset, "cnn", tmp_path / "b", seed=8)
    assert a.config_id != b.config_id
    ra = json.loads((a.out_dir / "run.json").read_text())
    rb = json.loads((b.out_dir / "run.json").read_text())
    assert ra["model"]["history"] != rb["model"]["history"]


def test_run_record_has_provenance(dataset: SyntheticDataset, tmp_path: Path) -> None:
    result = _run(dataset, "zscore", tmp_path)
    record = json.loads((result.out_dir / "run.json").read_text())
    assert record["started_at"] == FIXED_START.isoformat()
    assert record["run_id"] == result.run_id == f"{result.config_id}-20260102T030405000000Z"
    assert record["config_id"] == result.config_id
    assert result.config_id.endswith(record["config_hash"])
    assert record["git_dirty"] in (True, False, None)
    assert isinstance(record["git_sha"], str)


def test_run_never_overwrites_an_earlier_result(dataset: SyntheticDataset, tmp_path: Path) -> None:
    _run(dataset, "zscore", tmp_path)
    with pytest.raises(FileExistsError):
        _run(dataset, "zscore", tmp_path)


def test_cnn_run_saves_weights(dataset: SyntheticDataset, tmp_path: Path) -> None:
    result = _run(dataset, "cnn", tmp_path)
    assert (result.out_dir / "weights.pt").is_file()


def test_iforest_runs_are_deterministic_for_a_seed(dataset: SyntheticDataset, tmp_path: Path) -> None:
    a = _run(dataset, "iforest", tmp_path / "a")
    b = _run(dataset, "iforest", tmp_path / "b")
    sa = pl.read_parquet(a.out_dir / "test_scores.parquet")
    assert sa.equals(pl.read_parquet(b.out_dir / "test_scores.parquet"))


def test_train_split_with_attack_labels_is_refused(tmp_path: Path) -> None:
    ds = build_dataset(tmp_path / "hai")
    split = load_split(ds.root, "test1", ds.dataset_version)
    seg = split.segments[0]
    assert seg.labels is not None
    write_split(
        ds.root,
        "train1",
        seg.timestamps - 10_000_000,
        {t: seg.values[:, i] for i, t in enumerate(split.tags)},
        {"attack": seg.labels, "attack_P1": seg.labels},
    )
    with pytest.raises(ValueError, match="attack labels"):
        _run(ds, "zscore", tmp_path)


def test_test_labels_are_never_read(
    dataset: SyntheticDataset, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: dict[str, bool] = {}
    real = train_module.load_split

    def recording(root: Path, split: str, dataset_version: str, *, labels: bool = True) -> Split:
        asked[split] = labels
        return real(root, split, dataset_version, labels=labels)

    monkeypatch.setattr(train_module, "load_split", recording)
    _run(dataset, "zscore", tmp_path)
    assert asked == {"train1": True, "train2": True, "test1": False, "test2": False}


def test_a_release_waiting_for_its_exam_is_refused_before_any_data_is_read(tmp_path: Path) -> None:
    config = load_config(REPO_ROOT / "model/configs/hai-20.07/pca.yaml")
    with pytest.raises(ValueError, match="one-shot exam"):
        run(config, tmp_path / "artifacts")
    assert not (tmp_path / "artifacts").exists()


def test_the_threshold_covers_every_validation_segment(tmp_path: Path) -> None:
    ds = build_dataset(tmp_path / "hai")
    start = T0_MS + 1000 * 10_000
    stamps = start + 1000 * np.concatenate([np.arange(200), np.arange(300, 500)])
    columns = signals(10_000, 400, seed=2, noise=0.05)
    columns["P1_A"][300] += 50.0  # in the second of the two validation segments
    write_split(ds.root, "train3", stamps, columns)
    config = write_config(ds, "zscore", tmp_path / "configs")
    data = config.data.model_copy(update={"train_splits": ["train1", "train3"], "val_fraction": 0.2})
    fitted = train_module.fit_pipeline(config.model_copy(update={"data": data}))
    assert len(fitted.val_scores) == 2
    assert fitted.threshold == max(np.nanmax(s) for s in fitted.val_scores)
    assert fitted.val_false_alarm_events == 0


def test_config_hash_is_the_same_in_every_checkout(monkeypatch: pytest.MonkeyPatch) -> None:
    path = REPO_ROOT / "model/configs/pca.yaml"
    here = load_config(path).hash()
    monkeypatch.setattr(config_module, "REPO_ROOT", Path("/somewhere/else"))
    moved = load_config(path)
    assert moved.data.root == Path("/somewhere/else/data/processed/hai/21.03")
    assert moved.hash() == here
    outside = moved.data.model_copy(update={"root": Path("/other/data")})
    assert moved.model_copy(update={"data": outside}).hash() != here


def test_train_and_test_with_different_tags_is_refused(tmp_path: Path) -> None:
    ds = build_dataset(tmp_path / "hai")
    split = load_split(ds.root, "test2", ds.dataset_version)
    seg = split.segments[0]
    cols = {t: seg.values[:, i] for i, t in enumerate(split.tags) if t != "P1_D"}
    labels = seg.labels
    assert labels is not None
    write_split(ds.root, "test2", seg.timestamps, cols, {"attack": labels})
    with pytest.raises(ValueError, match="different tags"):
        _run(ds, "zscore", tmp_path)


def test_corrupted_data_stops_the_run_before_writing_scores(tmp_path: Path) -> None:
    ds = build_dataset(tmp_path / "hai")
    path = ds.root / "test1" / "features" / "part-00000.parquet"
    path.write_bytes(path.read_bytes() + b"x")
    config = write_config(ds, "zscore", tmp_path / "configs")
    with pytest.raises(ValueError, match="sha256"):
        run(config, tmp_path / "artifacts")
    assert not list((tmp_path / "artifacts").rglob("test_scores.parquet"))
