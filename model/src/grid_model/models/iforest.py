"""Baseline 3: Isolation Forest on single seconds. Score = how easily a point is isolated."""

from __future__ import annotations

import numpy as np
from sklearn.ensemble import IsolationForest

from grid_model.config import IForestConfig
from grid_model.models.base import FloatArray


class IForestDetector:
    def __init__(self, config: IForestConfig, seed: int) -> None:
        self.config = config
        self.seed = seed
        self.forest = IsolationForest(
            n_estimators=config.n_estimators,
            max_samples=config.max_samples,  # pyright: ignore[reportArgumentType] - sklearn stubs say str; int is documented
            random_state=seed,
            n_jobs=1,
        )

    def fit(self, fit: list[FloatArray], val: list[FloatArray]) -> None:
        del val
        stacked = np.concatenate(fit)
        rng = np.random.default_rng(self.seed)
        rows = rng.choice(stacked.shape[0], size=min(self.config.fit_rows, stacked.shape[0]), replace=False)
        self.forest.fit(stacked[np.sort(rows)])

    def score(self, values: FloatArray) -> FloatArray:
        # score_samples is higher for normal points; flip so higher means more anomalous.
        return -self.forest.score_samples(values)

    def describe(self) -> dict[str, object]:
        return {
            "architecture": "Isolation Forest",
            "n_estimators": self.config.n_estimators,
            "max_samples": self.config.max_samples,
            "parameters": None,
        }
