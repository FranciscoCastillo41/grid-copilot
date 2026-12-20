"""Layer: slow drift (ADR 0013).

A slow bias added to a sensor stays below a per-second line for a long time. Averaging a residual over a
long trailing window shrinks the noise and leaves the bias. The channels are the per-tag residuals of a
plant-wide PCA and the physics-pair residuals; each channel's trailing mean is measured in units of the
spread of that same trailing mean on fit data, which already accounts for how autocorrelated the residual
is.
"""

from __future__ import annotations

import numpy as np
from sklearn.decomposition import PCA

from grid_model.config import DriftConfig
from grid_model.models.base import FloatArray
from grid_model.models.physics import LagModels


def trailing_mean(x: FloatArray, window: int) -> FloatArray:
    """Mean of x[t - window + 1 .. t] per column; NaN unless all `window` values are finite (causal)."""
    finite = np.isfinite(x)
    filled = np.where(finite, x, 0.0)
    zeros = np.zeros((1, *x.shape[1:]))
    csum = np.concatenate([zeros, np.cumsum(filled, axis=0)])
    ccount = np.concatenate([zeros, np.cumsum(finite, axis=0)])
    out = np.full(x.shape, np.nan)
    if x.shape[0] >= window:
        total = csum[window:] - csum[:-window]
        count = ccount[window:] - ccount[:-window]
        out[window - 1 :] = np.where(count == window, total / window, np.nan)
    return out


class DriftDetector:
    def __init__(self, config: DriftConfig, seed: int, tags: list[str]) -> None:
        self.config = config
        self.pca = PCA(n_components=config.explained_variance, svd_solver="full", random_state=seed)
        self.physics = LagModels(config.pairs, config.lags, tags)
        self.center: FloatArray | None = None
        self.scale: FloatArray | None = None

    def _channels(self, values: FloatArray) -> FloatArray:
        pca_residual = values - self.pca.inverse_transform(self.pca.transform(values))
        return np.column_stack([pca_residual, self.physics.residuals(values)])

    def fit(self, fit: list[FloatArray], val: list[FloatArray]) -> None:
        self.pca.fit(np.concatenate(fit))
        self.physics.fit(fit)
        means = np.concatenate([trailing_mean(self._channels(f), self.config.window) for f in fit])
        means = means[np.isfinite(means).all(axis=1)]
        if means.shape[0] < 2:
            raise ValueError(f"fit segments are shorter than the {self.config.window} s drift window")
        self.center = means.mean(axis=0)
        self.scale = np.maximum(means.std(axis=0), 1e-6)

    def score(self, values: FloatArray) -> FloatArray:
        if self.center is None or self.scale is None:
            raise RuntimeError("fit before score")
        m = trailing_mean(self._channels(values), self.config.window)
        return np.max(np.abs(m - self.center) / self.scale, axis=1)

    def describe(self) -> dict[str, object]:
        return {
            "architecture": "trailing-mean drift of PCA per-tag and physics residuals, max over channels",
            "window_s": self.config.window,
            "pca_components": int(self.pca.n_components_),
            "physics": self.physics.describe(),
            "parameters": int(np.asarray(self.pca.components_).size + sum(c.size for c in self.physics.coef)),
        }
