"""Baseline 2: PCA reconstruction error. Catches broken correlations between tags, not just extreme values."""

from __future__ import annotations

import numpy as np
from sklearn.decomposition import PCA

from grid_model.config import PCAConfig
from grid_model.models.base import FloatArray, max_normalised_residual, per_tag_scale


class PCADetector:
    def __init__(self, config: PCAConfig, seed: int) -> None:
        self.config = config
        self.pca = PCA(n_components=config.explained_variance, svd_solver="full", random_state=seed)
        self.scale: FloatArray | None = None

    def _residual(self, values: FloatArray) -> FloatArray:
        recon = self.pca.inverse_transform(self.pca.transform(values))
        return values - recon

    def fit(self, fit: list[FloatArray], val: list[FloatArray]) -> None:
        self.pca.fit(np.concatenate(fit))
        self.scale = per_tag_scale([self._residual(v) for v in val])

    def score(self, values: FloatArray) -> FloatArray:
        if self.scale is None:
            raise RuntimeError("fit before score")
        return max_normalised_residual(self._residual(values), self.scale)

    def describe(self) -> dict[str, object]:
        return {
            "architecture": "PCA reconstruction, max normalised residual over tags",
            "components": int(self.pca.n_components_),
            "parameters": int(np.asarray(self.pca.components_).size + np.asarray(self.pca.mean_).size),
        }
