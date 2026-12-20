"""ADR 0013 layers: physics checks, per-subsystem PCA and slow drift, on small synthetic plants."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import numpy.typing as npt
import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from grid_model.config import DriftConfig, PhysicsConfig, PhysicsPair, SubsystemConfig, load_config
from grid_model.models.drift import DriftDetector, trailing_mean
from grid_model.models.physics import LagModels, PhysicsDetector, lagged
from grid_model.models.subsystem import OTHER, SubsystemDetector, group_of, groups

FloatArray = npt.NDArray[np.float64]

TAGS = ["P1_FCV01D", "P1_FCV01Z", "P1_FT01", "P2_A", "P2_B", "P2_C"]
PAIRS = [
    PhysicsPair(target="P1_FCV01Z", inputs=["P1_FCV01D"]),
    PhysicsPair(target="P1_FT01", inputs=["P1_FCV01Z"]),
]
LAGS = [0, 1, 2, 3, 5]
REPO = Path(__file__).resolve().parents[2]


def plant(n: int, seed: int) -> FloatArray:
    """Valve demand (smooth random walk), position = demand 2 s later, flow = 0.8 x position 1 s later; P2 is
    three correlated sines. Columns follow TAGS."""
    rng = np.random.default_rng(seed)
    d = np.convolve(rng.standard_normal(n + 50).cumsum(), np.ones(20) / 20, mode="same")[50:]
    d = (d - d.mean()) / d.std()
    z = np.concatenate([d[:2], d[:-2]]) + 0.02 * rng.standard_normal(n)
    ft = 0.8 * np.concatenate([z[:1], z[:-1]]) + 0.02 * rng.standard_normal(n)
    t = np.arange(n, dtype=np.float64)
    a = np.sin(2 * np.pi * t / 300)
    b = 2 * a + 0.05 * rng.standard_normal(n)
    c = np.cos(2 * np.pi * t / 300) + 0.05 * rng.standard_normal(n)
    return np.column_stack([d, z, ft, a, b, c])


def fit_split(n: int = 6000) -> tuple[list[FloatArray], list[FloatArray]]:
    return [plant(n, 1), plant(n, 2)], [plant(n // 2, 3)]


# --- physics ---------------------------------------------------------------------------------------------


def test_lagged_hand_case() -> None:
    v = np.arange(12, dtype=np.float64).reshape(6, 2)  # column 1 = 1, 3, 5, 7, 9, 11
    x = lagged(v, [1], [0, 2])
    np.testing.assert_array_equal(x[:, 0], 1.0)
    np.testing.assert_array_equal(x[:, 1], [1, 3, 5, 7, 9, 11])
    assert np.isnan(x[:2, 2]).all()
    np.testing.assert_array_equal(x[2:, 2], [1, 3, 5, 7])


def test_physics_learns_the_lag_and_catches_a_stuck_valve() -> None:
    fit, val = fit_split()
    det = PhysicsDetector(PhysicsConfig(lags=LAGS, pairs=PAIRS), TAGS)
    det.fit(fit, val)
    normal = plant(2000, 9)
    base = det.score(normal)
    assert np.isnan(base[: max(LAGS)]).all()
    assert np.nanpercentile(base, 99) < 6.0
    attacked = normal.copy()
    attacked[1000:1300, 1] = attacked[1000, 1]  # position frozen (spoofed) while demand keeps moving
    s = det.score(attacked)
    assert np.nanmax(s[1000:1300]) > 3 * np.nanpercentile(base, 99.9)


def test_physics_skips_pairs_with_missing_tags_and_refuses_none() -> None:
    pairs = [*PAIRS, PhysicsPair(target="P1_PCV02Z", inputs=["P1_PCV02D"])]
    m = LagModels(pairs, LAGS, TAGS)
    assert [p.target for p in m.used] == ["P1_FCV01Z", "P1_FT01"]
    assert len(m.skipped) == 1
    assert "P1_PCV02D" in m.skipped[0]
    with pytest.raises(ValueError, match="no physics pair"):
        LagModels([PhysicsPair(target="X", inputs=["Y"])], LAGS, TAGS)


def test_negative_lags_are_rejected() -> None:
    with pytest.raises(ValidationError):
        PhysicsConfig(lags=[0, -1], pairs=PAIRS)


@settings(max_examples=20, deadline=None)
@given(cut=st.integers(min_value=40, max_value=1900), seed=st.integers(min_value=0, max_value=10_000))
def test_layers_are_causal(cut: int, seed: int) -> None:
    """Changing the future never changes a score already emitted."""
    fit, val = fit_split(3000)
    physics = PhysicsDetector(PhysicsConfig(lags=LAGS, pairs=PAIRS), TAGS)
    physics.fit(fit, val)
    drift = DriftDetector(DriftConfig(window=30, explained_variance=0.99, lags=LAGS, pairs=PAIRS), 7, TAGS)
    drift.fit(fit, val)
    sub = SubsystemDetector(SubsystemConfig(explained_variance=0.9, group_quantile=0.999), 7, TAGS)
    sub.fit(fit, val)
    x = plant(2000, 5)
    y = x.copy()
    y[cut:] = np.random.default_rng(seed).standard_normal(y[cut:].shape) * 50
    for det in (physics, drift, sub):
        np.testing.assert_array_equal(det.score(x)[:cut], det.score(y)[:cut])


# --- subsystem -------------------------------------------------------------------------------------------


def test_groups_by_process_prefix() -> None:
    assert group_of("P1_FT01") == "P1"
    assert group_of("P4_ST_PT01") == "P4"
    assert group_of("x1001_05_SETPOINT_OUT") == OTHER
    # A one-tag group is left out: PCA would reconstruct its tag perfectly.
    assert groups(["P1_A", "P1_B", "P2_A", "x1", "x2", "P3_only"]) == {"P1": [0, 1], OTHER: [3, 4]}


def test_subsystem_scores_each_group_on_its_own_scale() -> None:
    fit, val = fit_split()
    det = SubsystemDetector(SubsystemConfig(explained_variance=0.9, group_quantile=0.999), 7, TAGS)
    det.fit(fit, val)
    normal = plant(2000, 9)
    for s in det.group_scores(normal).values():
        assert np.percentile(s, 50) < 1.0  # the 99.9th train-tail percentile is 1 by construction
    attacked = normal.copy()
    attacked[500:600, 4] = -2 * attacked[500:600, 3]  # P2_B flips against P2_A: P2 breaks, P1 does not
    groups_after = det.group_scores(attacked)
    assert groups_after["P2"][500:600].max() > 5
    assert groups_after["P1"][500:600].max() < 2
    np.testing.assert_array_equal(det.score(attacked), np.maximum(groups_after["P1"], groups_after["P2"]))


# --- drift -----------------------------------------------------------------------------------------------


def test_trailing_mean_hand_case() -> None:
    x = np.array([[1.0], [2.0], [3.0], [np.nan], [5.0], [6.0], [7.0]])
    m = trailing_mean(x, 3)
    assert np.isnan(m[:2, 0]).all()
    np.testing.assert_allclose(m[2, 0], 2.0)
    assert np.isnan(m[3:6, 0]).all()  # any NaN in the window
    np.testing.assert_allclose(m[6, 0], 6.0)
    assert np.isnan(trailing_mean(x[:2], 3)).all()


def test_drift_catches_a_slow_bias_that_physics_misses() -> None:
    fit, val = fit_split(8000)
    config = DriftConfig(window=300, explained_variance=0.99, lags=LAGS, pairs=PAIRS)
    drift = DriftDetector(config, 7, TAGS)
    drift.fit(fit, val)
    physics = PhysicsDetector(PhysicsConfig(lags=LAGS, pairs=PAIRS), TAGS)
    physics.fit(fit, val)
    normal = plant(4000, 9)
    d_base, p_base = drift.score(normal), physics.score(normal)
    assert np.isnan(d_base[:299]).all()
    attacked = normal.copy()
    attacked[2000:, 2] += np.linspace(0, 0.12, 2000)  # flow sensor creeps up by 6 noise sd over 33 min
    # Each layer's line: its own maximum on the same normal data (no false alarm there by construction).
    d_hits = np.flatnonzero(np.nan_to_num(drift.score(attacked), nan=-np.inf) > np.nanmax(d_base))
    p_hits = np.flatnonzero(np.nan_to_num(physics.score(attacked), nan=-np.inf) > np.nanmax(p_base))
    assert d_hits.size
    assert d_hits[0] >= 2000
    assert p_hits.size == 0 or d_hits[0] < p_hits[0] - 120  # the drift layer sees it minutes earlier


# --- configs ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("layer", ["subsystem", "physics", "drift", "pca", "cnn"])
def test_layer_hyperparameters_identical_across_versions(layer: str) -> None:
    """ADR 0013: hyperparameters are fixed; only the data section changes between dataset versions."""
    base = load_config(REPO / "model/configs" / f"{layer}.yaml").model_dump(mode="json")
    for version in ("hai-22.04", "hai-23.05"):
        other = load_config(REPO / "model/configs" / version / f"{layer}.yaml").model_dump(mode="json")
        for key in ("data", "dataset_version"):
            base.pop(key, None)
            other.pop(key, None)
        assert other == base, version
    raw = yaml.safe_load((REPO / "model/configs" / f"{layer}.yaml").read_text())
    assert raw["seed"] == 7
