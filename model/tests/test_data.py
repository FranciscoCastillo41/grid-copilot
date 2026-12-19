from __future__ import annotations

import itertools
import json
from pathlib import Path

import numpy as np
import numpy.typing as npt
import polars as pl
import pytest
from conftest import (
    ALL_TAGS,
    CONSTANT_TAG,
    DATASET_VERSION,
    T0_MS,
    VARYING_TAGS,
    SyntheticDataset,
    rewrite_manifest,
    signals,
    timestamp_series,
    write_split,
)
from hypothesis import given
from hypothesis import strategies as st
from sensor_frame import ContractError

from grid_model.data import (
    Normaliser,
    Segment,
    contiguous_runs,
    load_split,
    select,
    time_split,
    varying_tags,
)

IntArray = npt.NDArray[np.int64]
FloatArray = npt.NDArray[np.float64]


def _ts(start: int, n: int) -> IntArray:
    return T0_MS + 1000 * np.arange(start, start + n, dtype=np.int64)


def _seg(start: int, n: int, split: str = "s", value: float = 0.0) -> Segment:
    return Segment(split, _ts(start, n), np.full((n, 1), value), None)


# --- manifest / load_split -------------------------------------------------------------------------------


def test_load_valid_train_split(dataset: SyntheticDataset) -> None:
    split = load_split(dataset.root, "train1", DATASET_VERSION)
    assert split.tags == ALL_TAGS
    assert len(split.segments) == 1
    seg = split.segments[0]
    assert len(seg) == 1500
    assert seg.values.shape == (1500, 5)
    assert seg.labels is None
    assert seg.timestamps[0] == T0_MS
    assert len(split.manifest_sha256) == 64


def test_load_valid_test_split_has_labels(dataset: SyntheticDataset) -> None:
    split = load_split(dataset.root, "test1", DATASET_VERSION)
    labels = split.segments[0].labels
    assert labels is not None
    expected = np.zeros(1500, dtype=np.int64)
    for a, b in dataset.attacks["test1"]:
        expected[a:b] = 1
    np.testing.assert_array_equal(labels, expected)


def test_missing_manifest_refused(dataset: SyntheticDataset) -> None:
    (dataset.root / "train1" / "manifest.json").unlink()
    with pytest.raises(ContractError, match="no manifest"):
        load_split(dataset.root, "train1", DATASET_VERSION)


def test_missing_split_directory_refused(dataset: SyntheticDataset) -> None:
    with pytest.raises(ContractError, match="no manifest"):
        load_split(dataset.root, "nope", DATASET_VERSION)


def test_wrong_schema_version_refused(dataset: SyntheticDataset) -> None:
    rewrite_manifest(dataset.root / "train1", schema_version="sensor_frame.v2")
    with pytest.raises(ContractError, match="schema_version"):
        load_split(dataset.root, "train1", DATASET_VERSION)


def test_wrong_dataset_version_refused(dataset: SyntheticDataset) -> None:
    with pytest.raises(ContractError, match="dataset_version"):
        load_split(dataset.root, "train1", "23.05")


def test_tampered_output_refused(dataset: SyntheticDataset) -> None:
    path = dataset.root / "train1" / "features" / "part-00000.parquet"
    path.write_bytes(path.read_bytes() + b"\x00")
    with pytest.raises(ContractError, match="sha256"):
        load_split(dataset.root, "train1", DATASET_VERSION)


def test_tampered_labels_refused(dataset: SyntheticDataset) -> None:
    path = dataset.root / "test1" / "labels" / "part-00000.parquet"
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 0xFF
    path.write_bytes(bytes(data))
    with pytest.raises(ContractError, match="sha256"):
        load_split(dataset.root, "test1", DATASET_VERSION)


def test_missing_output_file_refused(dataset: SyntheticDataset) -> None:
    (dataset.root / "test1" / "labels" / "part-00000.parquet").unlink()
    with pytest.raises(ContractError, match="missing"):
        load_split(dataset.root, "test1", DATASET_VERSION)


def test_unlisted_parquet_file_refused(dataset: SyntheticDataset) -> None:
    """A stale or extra part file that the manifest does not list must not be read unverified."""
    features = dataset.root / "train1" / "features"
    (features / "part-00001.parquet").write_bytes((features / "part-00000.parquet").read_bytes())
    with pytest.raises(ContractError, match="not listed"):
        load_split(dataset.root, "train1", DATASET_VERSION)


def test_infinite_values_refused(tmp_path: Path) -> None:
    cols = signals(0, 50, seed=1, noise=0.05)
    cols["P1_A"][10] = np.inf
    write_split(tmp_path, "train1", _ts(0, 50), cols)
    with pytest.raises(ContractError, match="non-finite"):
        load_split(tmp_path, "train1", DATASET_VERSION)


def test_null_values_refused(tmp_path: Path) -> None:
    cols = signals(0, 50, seed=1, noise=0.05)
    cols["P1_A"][10] = np.nan  # written as a Parquet null
    write_split(tmp_path, "train1", _ts(0, 50), cols)
    with pytest.raises(ContractError, match="null"):
        load_split(tmp_path, "train1", DATASET_VERSION)


def test_manifest_tag_missing_from_features_refused(tmp_path: Path) -> None:
    cols = signals(0, 50, seed=1, noise=0.05)
    split_dir = write_split(tmp_path, "train1", _ts(0, 50), cols)
    manifest = json.loads((split_dir / "manifest.json").read_text())
    rewrite_manifest(split_dir, tags=[*manifest["tags"], "P1_GHOST"])
    with pytest.raises(ContractError, match="P1_GHOST"):
        load_split(tmp_path, "train1", DATASET_VERSION)


def test_label_timestamps_must_match_features(tmp_path: Path) -> None:
    cols = signals(0, 50, seed=1, noise=0.05)
    split_dir = write_split(tmp_path, "t", _ts(0, 50), cols, {"attack": np.zeros(50, dtype=np.int64)})
    # Rewrite labels on shifted timestamps, then fix the manifest hash so only the content check can fire.
    lab = split_dir / "labels" / "part-00000.parquet"
    pl.DataFrame(
        [timestamp_series(_ts(1, 50)), pl.Series("attack", np.zeros(50), dtype=pl.Int8)]
    ).write_parquet(lab)
    manifest = json.loads((split_dir / "manifest.json").read_text())
    import hashlib

    for out in manifest["outputs"]:
        if out["path"].startswith("labels"):
            out["sha256"] = hashlib.sha256(lab.read_bytes()).hexdigest()
            out["bytes"] = lab.stat().st_size
    rewrite_manifest(split_dir, outputs=manifest["outputs"])
    with pytest.raises(ContractError, match="label timestamps"):
        load_split(tmp_path, "t", DATASET_VERSION)


def test_train_split_with_all_zero_labels_loads(tmp_path: Path) -> None:
    cols = signals(0, 50, seed=1, noise=0.05)
    write_split(tmp_path, "train1", _ts(0, 50), cols, {"attack": np.zeros(50, dtype=np.int64)})
    split = load_split(tmp_path, "train1", DATASET_VERSION)
    labels = split.segments[0].labels
    assert labels is not None
    assert not labels.any()


def test_unsorted_rows_on_disk_refused(tmp_path: Path) -> None:
    """The contract says timestamps strictly increase on disk; the shared reader refuses anything else."""
    cols = signals(0, 50, seed=1, noise=0.05)
    order = np.random.default_rng(0).permutation(50)
    write_split(tmp_path, "train1", _ts(0, 50)[order], {k: v[order] for k, v in cols.items()})
    with pytest.raises(ContractError, match="strictly increasing"):
        load_split(tmp_path, "train1", DATASET_VERSION)


def test_labels_not_read_when_not_requested(dataset: SyntheticDataset) -> None:
    split = load_split(dataset.root, "test1", DATASET_VERSION, labels=False)
    assert all(seg.labels is None for seg in split.segments)


def test_duplicate_timestamps_on_disk_refused(tmp_path: Path) -> None:
    ts = _ts(0, 50)
    ts[20] = ts[19]
    write_split(tmp_path, "train1", ts, signals(0, 50, seed=1, noise=0.05))
    with pytest.raises(ContractError, match="strictly increasing"):
        load_split(tmp_path, "train1", DATASET_VERSION)


def test_gap_splits_segments(tmp_path: Path) -> None:
    ts = np.concatenate([_ts(0, 30), _ts(40, 20)])
    write_split(tmp_path, "train1", ts, signals(0, 50, seed=1, noise=0.05))
    split = load_split(tmp_path, "train1", DATASET_VERSION)
    assert [len(s) for s in split.segments] == [30, 20]


def test_single_row_split(tmp_path: Path) -> None:
    write_split(tmp_path, "train1", _ts(0, 1), signals(0, 1, seed=1, noise=0.05))
    split = load_split(tmp_path, "train1", DATASET_VERSION)
    assert [len(s) for s in split.segments] == [1]


# --- contiguous_runs -------------------------------------------------------------------------------------


def test_contiguous_runs_hand_cases() -> None:
    assert contiguous_runs(np.array([], dtype=np.int64)) == []
    assert contiguous_runs(np.array([5000], dtype=np.int64)) == [(0, 1)]
    assert contiguous_runs(np.array([0, 1000, 2000], dtype=np.int64)) == [(0, 3)]
    assert contiguous_runs(np.array([0, 1000, 3000, 4000, 9000], dtype=np.int64)) == [(0, 2), (2, 4), (4, 5)]


@pytest.mark.parametrize("bad", [[0, 1000, 1000], [0, 2000, 1000], [3000, 2000]])
def test_contiguous_runs_rejects_duplicates_and_disorder(bad: list[int]) -> None:
    with pytest.raises(ContractError):
        contiguous_runs(np.array(bad, dtype=np.int64))


@given(
    start=st.integers(min_value=0, max_value=10**12),
    steps=st.lists(st.sampled_from([1000, 1000, 1000, 2000, 5000, 61_000]), max_size=200),
)
def test_runs_partition_index_range(start: int, steps: list[int]) -> None:
    ts = start + np.concatenate([[0], np.cumsum(steps)]).astype(np.int64)
    runs = contiguous_runs(ts)
    assert runs[0][0] == 0
    assert runs[-1][1] == ts.shape[0]
    for (_, stop), (nxt_start, _) in itertools.pairwise(runs):
        assert stop == nxt_start
        assert ts[nxt_start] - ts[stop - 1] != 1000  # a break really is a gap
    for a, b in runs:
        assert b > a
        assert np.all(np.diff(ts[a:b]) == 1000)


@given(
    steps=st.lists(st.integers(min_value=1, max_value=5000), min_size=1, max_size=50),
    bad_at=st.integers(min_value=0, max_value=49),
    bad_step=st.integers(min_value=-5000, max_value=0),
)
def test_non_increasing_step_always_raises(steps: list[int], bad_at: int, bad_step: int) -> None:
    steps = list(steps)
    steps[bad_at % len(steps)] = bad_step
    ts = np.concatenate([[10**9], 10**9 + np.cumsum(steps)]).astype(np.int64)
    with pytest.raises(ContractError):
        contiguous_runs(ts)


# --- time_split ------------------------------------------------------------------------------------------


@given(
    lengths=st.lists(st.integers(min_value=1, max_value=40), min_size=1, max_size=6),
    gaps=st.lists(st.integers(min_value=1, max_value=100), min_size=6, max_size=6),
    val_fraction=st.floats(min_value=0.05, max_value=0.95),
    shuffle_seed=st.integers(min_value=0, max_value=1000),
)
def test_time_split_properties(
    lengths: list[int], gaps: list[int], val_fraction: float, shuffle_seed: int
) -> None:
    segments: list[Segment] = []
    cursor = 0
    for n, gap in zip(lengths, gaps, strict=False):
        segments.append(_seg(cursor, n))
        cursor += n + gap
    total = sum(lengths)
    n_val = round(total * val_fraction)
    shuffled = [segments[i] for i in np.random.default_rng(shuffle_seed).permutation(len(segments))]
    if n_val == 0 or n_val == total:
        with pytest.raises(ValueError, match="empty"):
            time_split(shuffled, val_fraction, 0)
        return
    fit, val = time_split(shuffled, val_fraction, 0)
    fit_ts = np.concatenate([s.timestamps for s in fit])
    val_ts = np.concatenate([s.timestamps for s in val])
    assert fit_ts.max() < val_ts.min()
    assert len(fit_ts) + len(val_ts) == total
    assert len(val_ts) == n_val
    assert abs(len(val_ts) / total - val_fraction) <= 0.5 / total + 1e-12
    expected = np.sort(np.concatenate([s.timestamps for s in segments]))
    np.testing.assert_array_equal(np.concatenate([fit_ts, val_ts]), expected)
    for s in [*fit, *val]:
        assert len(s) > 0
        assert np.all(np.diff(s.timestamps) == 1000)


def test_time_split_cuts_inside_a_segment() -> None:
    fit, val = time_split([_seg(0, 100)], 0.25, 0)
    assert [len(s) for s in fit] == [75]
    assert [len(s) for s in val] == [25]
    assert fit[0].timestamps[-1] + 1000 == val[0].timestamps[0]


def test_time_split_keeps_labels_aligned() -> None:
    seg = Segment("s", _ts(0, 10), np.arange(10.0).reshape(10, 1), np.arange(10, dtype=np.int64))
    fit, val = time_split([seg], 0.3, 0)
    np.testing.assert_array_equal(fit[0].values[:, 0], np.arange(7.0))
    assert val[0].labels is not None
    np.testing.assert_array_equal(val[0].labels, [7, 8, 9])
    np.testing.assert_array_equal(val[0].values[:, 0], [7.0, 8.0, 9.0])


def test_time_split_overlapping_segments_raise() -> None:
    with pytest.raises(ContractError, match="duplicate"):
        time_split([_seg(0, 50, "a"), _seg(40, 50, "b")], 0.2, 0)


def test_time_split_touching_timestamp_raises() -> None:
    with pytest.raises(ContractError, match="duplicate"):
        time_split([_seg(0, 50, "a"), _seg(49, 10, "b")], 0.2, 0)


@given(
    n=st.integers(min_value=50, max_value=300),
    val_fraction=st.floats(min_value=0.1, max_value=0.5),
    purge_s=st.integers(min_value=0, max_value=10),
)
def test_time_split_purge_gap(n: int, val_fraction: float, purge_s: int) -> None:
    """Every fit row is more than `purge_s` s before every validation row; only purged rows vanish."""
    fit, val = time_split([_seg(0, n)], val_fraction, purge_s)
    fit_ts = np.concatenate([s.timestamps for s in fit])
    val_ts = np.concatenate([s.timestamps for s in val])
    assert val_ts.min() - fit_ts.max() > purge_s * 1000
    assert len(fit_ts) + len(val_ts) + purge_s == n


def test_time_split_never_random_same_input_same_output() -> None:
    a = time_split([_seg(0, 100), _seg(500, 100)], 0.3, 0)
    b = time_split([_seg(0, 100), _seg(500, 100)], 0.3, 0)
    for x, y in zip(a, b, strict=True):
        assert [s.timestamps.tolist() for s in x] == [s.timestamps.tolist() for s in y]


# --- varying_tags / select / Normaliser ------------------------------------------------------------------


def test_varying_tags_drops_constant() -> None:
    values = np.column_stack([np.arange(10.0), np.full(10, 3.0), np.arange(10.0)[::-1]])
    seg = Segment("s", _ts(0, 10), values, None)
    assert varying_tags([seg], ["a", "const", "b"]) == ["a", "b"]


def test_varying_tags_constant_per_segment_but_not_overall_is_kept() -> None:
    s1 = Segment("s", _ts(0, 5), np.full((5, 1), 1.0), None)
    s2 = Segment("s", _ts(10, 5), np.full((5, 1), 2.0), None)
    assert varying_tags([s1, s2], ["a"]) == ["a"]


def test_varying_tags_on_synthetic_data(dataset: SyntheticDataset) -> None:
    split = load_split(dataset.root, "train1", DATASET_VERSION)
    assert varying_tags(split.segments, split.tags) == VARYING_TAGS
    assert CONSTANT_TAG not in VARYING_TAGS


def test_select_reorders_and_keeps_metadata() -> None:
    seg = Segment("s", _ts(0, 3), np.arange(9.0).reshape(3, 3), np.array([0, 1, 0], dtype=np.int64))
    out = select(seg, ["a", "b", "c"], ["c", "a"])
    np.testing.assert_array_equal(out.values, seg.values[:, [2, 0]])
    assert out.labels is not None
    np.testing.assert_array_equal(out.labels, [0, 1, 0])
    np.testing.assert_array_equal(out.timestamps, seg.timestamps)


def test_normaliser_hand_example() -> None:
    seg = Segment("s", _ts(0, 4), np.array([[1.0, 10.0], [3.0, 10.0], [1.0, 30.0], [3.0, 30.0]]), None)
    norm = Normaliser.fit([seg], ["a", "b"])
    np.testing.assert_allclose(norm.mean, [2.0, 20.0])
    np.testing.assert_allclose(norm.std, [1.0, 10.0])  # population std
    np.testing.assert_allclose(norm.transform(seg.values)[:, 0], [-1.0, 1.0, -1.0, 1.0])
    assert norm.to_json() == {"tags": ["a", "b"], "mean": [2.0, 20.0], "std": [1.0, 10.0]}


def test_normaliser_fitted_on_fit_only() -> None:
    values = np.arange(100.0).reshape(100, 1)
    seg = Segment("s", _ts(0, 100), values, None)
    fit, val = time_split([seg], 0.2, 0)
    norm = Normaliser.fit(fit, ["a"])
    assert norm.mean[0] == pytest.approx(np.mean(np.arange(80.0)))
    assert norm.mean[0] != pytest.approx(np.mean(values))
    # Validation rows are allowed to fall outside what the fit data spanned.
    assert norm.transform(val[0].values).max() > norm.transform(fit[0].values).max()


def test_normaliser_refuses_constant_tag() -> None:
    seg = Segment("s", _ts(0, 5), np.full((5, 1), 2.0), None)
    with pytest.raises(ValueError, match="constant"):
        Normaliser.fit([seg], ["a"])


def test_normaliser_spans_multiple_segments() -> None:
    s1 = Segment("s", _ts(0, 2), np.array([[0.0], [2.0]]), None)
    s2 = Segment("s", _ts(10, 2), np.array([[4.0], [6.0]]), None)
    norm = Normaliser.fit([s1, s2], ["a"])
    assert norm.mean[0] == pytest.approx(3.0)
