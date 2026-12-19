"""What every detector provides. Inputs are already normalised with the fit-data `Normaliser`."""

from __future__ import annotations

from typing import Protocol

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float64]


class Detector(Protocol):
    def fit(self, fit: list[FloatArray], val: list[FloatArray]) -> None:
        """Learn normal behaviour from `fit`. `val` may only be used for calibration or early stopping."""
        ...

    def score(self, values: FloatArray) -> FloatArray:
        """Raw anomaly score per row of one contiguous segment, shape (T,). NaN where no score exists yet."""
        ...

    def describe(self) -> dict[str, object]:
        """Architecture, parameter count and fitted calibration, for the run record."""
        ...


def per_tag_scale(residuals: list[FloatArray]) -> FloatArray:
    """Std of each tag's residual on calibration data, floored so a perfect tag cannot divide by 0."""
    stacked = np.concatenate([r[~np.isnan(r).any(axis=1)] for r in residuals])
    return np.maximum(stacked.std(axis=0), 1e-6)


def max_normalised_residual(residual: FloatArray, scale: FloatArray) -> FloatArray:
    """Score = the worst tag's residual in units of its normal spread. Keeps one-tag attacks visible."""
    return np.max(np.abs(residual) / scale, axis=1)
