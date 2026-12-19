"""Baseline 1: per-tag z-score. Score = largest |z| across tags (smoothing is applied later, causally)."""

from __future__ import annotations

import numpy as np

from grid_model.config import ZScoreConfig
from grid_model.models.base import FloatArray


class ZScoreDetector:
    def __init__(self, config: ZScoreConfig) -> None:
        self.config = config

    def fit(self, fit: list[FloatArray], val: list[FloatArray]) -> None:
        # Inputs are already z-scored by the fit-data Normaliser: nothing left to learn.
        del fit, val

    def score(self, values: FloatArray) -> FloatArray:
        return np.max(np.abs(values), axis=1)

    def describe(self) -> dict[str, object]:
        return {"architecture": "per-tag z-score, max over tags", "parameters": 0}
