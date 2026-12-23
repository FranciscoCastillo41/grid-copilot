from __future__ import annotations

import numpy as np
import numpy.typing as npt
import pytest
import torch
from conftest import VARYING_TAGS, signals
from hypothesis import given, settings
from hypothesis import strategies as st

from grid_model.config import CNNConfig, IForestConfig, PCAConfig, ZScoreConfig
from grid_model.models.base import max_normalised_residual, per_tag_scale
from grid_model.models.cnn import CausalForecaster, CNNDetector, gather_windows, window_ends
from grid_model.models.iforest import IForestDetector
from grid_model.models.pca import PCADetector
from grid_model.models.zscore import ZScoreDetector

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.int64]


def normal_data(start: int, n: int, seed: int, noise: float = 0.05) -> FloatArray:
    """Standardised varying tags, shape (n, 4)."""
    cols = signals(start, n, seed, noise)
    raw = np.column_stack([cols[t] for t in VARYING_TAGS])
    ref = np.column_stack([signals(0, 1500, 99, 0.05)[t] for t in VARYING_TAGS])
    return (raw - ref.mean(axis=0)) / ref.std(axis=0)


def cnn_config(**overrides: int | float) -> CNNConfig:
    base: dict[str, int | float | str] = {
        "kind": "cnn",
        "window": 8,
        "channels": 8,
        "kernel_size": 3,
        "layers": 2,
        "epochs": 2,
        "batch_size": 64,
        "learning_rate": 0.01,
        "train_stride": 4,
        "patience": 2,
        "threads": 1,
    }
    base.update(overrides)
    return CNNConfig.model_validate(base)


# --- windowing -------------------------------------------------------------------------------------------


def test_window_ends_hand_cases() -> None:
    np.testing.assert_array_equal(window_ends(10, 4, 3), [4, 7])
    np.testing.assert_array_equal(window_ends(10, 4, 1), [4, 5, 6, 7, 8, 9])
    assert window_ends(4, 4, 1).size == 0  # no row left to predict
    assert window_ends(3, 4, 1).size == 0
    assert window_ends(0, 4, 1).size == 0
    np.testing.assert_array_equal(window_ends(5, 4, 1), [4])


def test_gather_windows_shape_and_exact_rows() -> None:
    n, tags, window = 30, 3, 5
    values = np.arange(n * tags, dtype=np.float64).reshape(n, tags)
    ends = window_ends(n, window, 1)
    w = gather_windows(values, ends, window)
    assert w.shape == (len(ends), window, tags)
    for k, t in enumerate(ends):
        np.testing.assert_array_equal(w[k], values[t - window : t])
        assert not np.any(np.all(w[k] == values[t], axis=1))  # target row t is never in its own window


@given(
    length=st.integers(min_value=0, max_value=60),
    window=st.integers(min_value=1, max_value=12),
    stride=st.integers(min_value=1, max_value=7),
)
def test_windows_never_include_target_or_cross_segment_edges(length: int, window: int, stride: int) -> None:
    ends = window_ends(length, window, stride)
    assert np.all(ends >= window)
    assert np.all(ends < length)
    assert np.all(np.diff(ends) == stride)
    if ends.size:
        values = np.arange(length, dtype=np.float64).reshape(length, 1)
        w = gather_windows(values, ends, window)
        assert w.shape == (ends.size, window, 1)
        assert np.all(w[:, -1, 0] == ends - 1)  # last input row is t - 1
        assert np.all(w[:, 0, 0] == ends - window)
        assert np.all(w.max(axis=(1, 2)) < ends)  # every input row precedes the target


# --- CausalForecaster ------------------------------------------------------------------------------------


def test_forecaster_output_shape() -> None:
    torch.manual_seed(0)
    net = CausalForecaster(n_tags=4, channels=6, kernel_size=3, layers=3).eval()
    out = net(torch.zeros(5, 16, 4))
    assert out.shape == (5, 4)


def test_forecaster_output_depends_on_last_input_row() -> None:
    torch.manual_seed(0)
    net = CausalForecaster(4, 6, 3, 2).eval()
    x = torch.randn(3, 10, 4)
    y = x.clone()
    y[:, -1, :] += 1.0
    with torch.no_grad():
        assert not torch.allclose(net(x), net(y))


def test_forecaster_batch_items_are_independent() -> None:
    torch.manual_seed(0)
    net = CausalForecaster(4, 6, 3, 2).eval()
    x = torch.randn(6, 10, 4)
    with torch.no_grad():
        batch = net(x)
        single = torch.cat([net(x[i : i + 1]) for i in range(6)])
    torch.testing.assert_close(batch, single, rtol=1e-5, atol=1e-6)


def test_forecaster_body_is_causal() -> None:
    """Changing input positions after p never changes the conv stack's activations at positions <= p."""
    torch.manual_seed(0)
    net = CausalForecaster(4, 6, 3, 3).eval()
    x = torch.randn(2, 20, 4)
    for p in (0, 5, 12, 18):
        y = x.clone()
        y[:, p + 1 :, :] = torch.randn(2, 19 - p, 4)
        with torch.no_grad():
            a = net.body(x.transpose(1, 2))
            b = net.body(y.transpose(1, 2))
        torch.testing.assert_close(a[:, :, : p + 1], b[:, :, : p + 1], rtol=0, atol=0)


def test_forecaster_is_persistence_plus_correction() -> None:
    torch.manual_seed(0)
    net = CausalForecaster(3, 4, 3, 1).eval()
    torch.nn.init.zeros_(net.head.weight)
    torch.nn.init.zeros_(net.head.bias)
    x = torch.randn(2, 7, 3)
    with torch.no_grad():
        torch.testing.assert_close(net(x), x[:, -1, :])


@settings(max_examples=15, deadline=None)
@given(
    k=st.integers(min_value=0, max_value=39),
    seed=st.integers(min_value=0, max_value=1000),
)
def test_cnn_residual_does_not_depend_on_future_rows(k: int, seed: int) -> None:
    det = CNNDetector(cnn_config(), seed=3, n_tags=4)
    rng = np.random.default_rng(seed)
    values = rng.standard_normal((40, 4))
    changed = values.copy()
    changed[k + 1 :] = rng.standard_normal((39 - k, 4))
    a = det.residual(values)
    b = det.residual(changed)
    np.testing.assert_array_equal(a[: k + 1], b[: k + 1])  # NaN warm-up rows included


def test_cnn_residual_warmup_is_nan_and_rest_finite() -> None:
    det = CNNDetector(cnn_config(window=8), seed=3, n_tags=4)
    res = det.residual(normal_data(0, 50, 1))
    assert res.shape == (50, 4)
    assert np.isnan(res[:8]).all()
    assert np.isfinite(res[8:]).all()


def test_cnn_residual_on_segment_shorter_than_window_is_all_nan() -> None:
    det = CNNDetector(cnn_config(window=8), seed=3, n_tags=4)
    assert np.isnan(det.residual(normal_data(0, 8, 1))).all()
    assert det.residual(np.zeros((0, 4))).shape == (0, 4)


def test_cnn_score_before_fit_raises() -> None:
    det = CNNDetector(cnn_config(), seed=3, n_tags=4)
    with pytest.raises(RuntimeError, match="fit"):
        det.score(normal_data(0, 30, 1))


def test_cnn_fit_and_score_shapes_and_describe() -> None:
    det = CNNDetector(cnn_config(), seed=3, n_tags=4)
    fit = [normal_data(0, 300, 1), normal_data(400, 300, 2)]
    val = [normal_data(800, 150, 3)]
    det.fit(fit, val)
    score = det.score(normal_data(1000, 100, 4))
    assert score.shape == (100,)
    assert np.isnan(score[:8]).all()
    assert np.isfinite(score[8:]).all()
    assert np.all(score[8:] >= 0)
    info = det.describe()
    assert info["window"] == 8
    assert isinstance(info["parameters"], int)
    assert info["parameters"] > 0
    assert info["epochs_run"] == len(det.history) <= 2


def test_cnn_scale_comes_from_the_validation_residuals() -> None:
    det = CNNDetector(cnn_config(), seed=3, n_tags=4)
    val = normal_data(800, 150, 3, noise=0.5)
    det.fit([normal_data(0, 300, 1)], [val])
    assert det.scale is not None
    np.testing.assert_allclose(det.scale, per_tag_scale([det.residual(val)]))


def test_cnn_fit_does_not_cross_segment_edges() -> None:
    """Two short segments yield exactly the windows of each, not windows spanning the join."""
    det = CNNDetector(cnn_config(window=8, train_stride=1), seed=3, n_tags=4)
    x, y = det._pairs([normal_data(0, 20, 1), normal_data(400, 20, 2)], 1)  # pyright: ignore[reportPrivateUsage]
    assert x.shape == (2 * 12, 8, 4)
    assert y.shape == (2 * 12, 4)


def test_cnn_detects_a_spike_on_one_tag() -> None:
    det = CNNDetector(cnn_config(epochs=6), seed=3, n_tags=4)
    det.fit([normal_data(0, 600, 1)], [normal_data(700, 200, 2)])
    clean = normal_data(1000, 100, 5)
    hit = clean.copy()
    hit[50:55, 1] += 10.0
    assert det.score(hit)[50] > 10 * np.nanmax(det.score(clean))  # onset of the jump


# --- baselines -------------------------------------------------------------------------------------------


def test_zscore_hand_example() -> None:
    det = ZScoreDetector(ZScoreConfig())
    det.fit([np.zeros((2, 2))], [np.zeros((2, 2))])
    out = det.score(np.array([[1.0, -3.0], [0.5, 0.2], [-0.1, 0.0]]))
    np.testing.assert_allclose(out, [3.0, 0.5, 0.1])
    assert det.describe()["parameters"] == 0


def test_zscore_shape_on_empty_and_single_row() -> None:
    det = ZScoreDetector(ZScoreConfig())
    assert det.score(np.zeros((0, 3))).shape == (0,)
    assert det.score(np.ones((1, 3))).shape == (1,)


def test_pca_scores_correlation_break_higher_than_normal() -> None:
    det = PCADetector(PCAConfig.model_validate({"kind": "pca", "explained_variance": 0.99}), seed=1)
    det.fit([normal_data(0, 800, 1)], [normal_data(900, 400, 2)])
    clean = normal_data(2000, 300, 3)
    hit = clean.copy()
    hit[100:130, 0] += 6.0
    s_clean, s_hit = det.score(clean), det.score(hit)
    assert s_clean.shape == (300,)
    assert np.isfinite(s_clean).all()
    assert s_hit[100:130].min() > 3 * s_clean.max()
    assert det.describe()["components"] == 2
    np.testing.assert_array_equal(s_hit[:100], s_clean[:100])  # rows are scored independently


def test_pca_score_before_fit_raises() -> None:
    det = PCADetector(PCAConfig.model_validate({"kind": "pca", "explained_variance": 0.9}), seed=1)
    with pytest.raises(RuntimeError, match="fit"):
        det.score(np.zeros((3, 4)))


def test_iforest_scores_outliers_higher_and_is_seeded() -> None:
    cfg = IForestConfig.model_validate(
        {"kind": "iforest", "n_estimators": 30, "max_samples": 64, "fit_rows": 500}
    )
    fit = [normal_data(0, 800, 1)]
    a, b = IForestDetector(cfg, seed=5), IForestDetector(cfg, seed=5)
    a.fit(fit, [])
    b.fit(fit, [])
    clean = normal_data(2000, 200, 3)
    hit = clean.copy()
    hit[50] += 15.0
    sa = a.score(hit)
    assert sa.shape == (200,)
    np.testing.assert_array_equal(sa, b.score(hit))
    assert sa[50] > np.delete(sa, 50).max()


def test_iforest_fit_rows_larger_than_data_is_ok() -> None:
    cfg = IForestConfig.model_validate(
        {"kind": "iforest", "n_estimators": 5, "max_samples": 16, "fit_rows": 10_000}
    )
    det = IForestDetector(cfg, seed=0)
    det.fit([normal_data(0, 100, 1)], [])
    assert det.score(normal_data(200, 10, 2)).shape == (10,)


# --- base helpers ----------------------------------------------------------------------------------------


def test_per_tag_scale_floors_and_skips_nan_rows() -> None:
    r = np.array([[np.nan, np.nan], [1.0, 0.0], [-1.0, 0.0]])
    scale = per_tag_scale([r])
    np.testing.assert_allclose(scale, [1.0, 1e-6])


def test_max_normalised_residual_hand_example() -> None:
    residual = np.array([[1.0, -4.0], [0.5, 0.5]])
    scale = np.array([1.0, 2.0])
    np.testing.assert_allclose(max_normalised_residual(residual, scale), [2.0, 0.5])
