"""Layer: physics and process-consistency checks (ADR 0013).

Each declared pair predicts a target tag (a valve position, a converted flow, a flow) from its inputs (the
valve demand, the raw flow, the valve position) at fixed causal lags, with a linear model fitted by least
squares on fit data. An attack that spoofs one side of a physical relationship leaves a residual even when
every tag on its own looks normal.
"""

from __future__ import annotations

import numpy as np

from grid_model.config import PhysicsConfig, PhysicsPair
from grid_model.models.base import FloatArray


def lagged(values: FloatArray, columns: list[int], lags: list[int]) -> FloatArray:
    """Design matrix `[1, x_c(t - l) for c in columns for l in lags]` per row; NaN rows before max(lags)."""
    n = values.shape[0]
    out = np.full((n, 1 + len(columns) * len(lags)), np.nan)
    out[:, 0] = 1.0
    j = 1
    for c in columns:
        for lag in lags:
            if lag < n:
                out[lag:, j] = values[: n - lag, c]
            j += 1
    return out


class LagModels:
    """Fitted lagged linear models for the usable pairs; residuals per pair, NaN during warm-up."""

    def __init__(self, pairs: list[PhysicsPair], lags: list[int], tags: list[str]) -> None:
        self.lags = sorted(set(lags))
        self.tags = tags
        self.used: list[PhysicsPair] = []
        self.skipped: list[str] = []
        for p in pairs:
            missing = [t for t in [p.target, *p.inputs] if t not in tags]
            if missing:
                self.skipped.append(f"{p.target} <- {', '.join(p.inputs)} (missing or constant: {missing})")
            else:
                self.used.append(p)
        if not self.used:
            raise ValueError(
                f"no physics pair has all its tags among the varying tags; skipped: {self.skipped}"
            )
        self.coef: list[FloatArray] = []

    def fit(self, fit: list[FloatArray]) -> None:
        self.coef = []
        for p in self.used:
            cols = [self.tags.index(t) for t in p.inputs]
            target = self.tags.index(p.target)
            xs = [lagged(v, cols, self.lags) for v in fit]
            x = np.concatenate(xs)
            y = np.concatenate([v[:, target] for v in fit])
            ok = np.isfinite(x).all(axis=1)
            coef, *_ = np.linalg.lstsq(x[ok], y[ok], rcond=None)
            self.coef.append(coef)

    def residuals(self, values: FloatArray) -> FloatArray:
        """(T, pairs): target minus prediction. NaN until the largest lag has history."""
        if not self.coef:
            raise RuntimeError("fit before residuals")
        out = np.empty((values.shape[0], len(self.used)))
        for i, (p, coef) in enumerate(zip(self.used, self.coef, strict=True)):
            x = lagged(values, [self.tags.index(t) for t in p.inputs], self.lags)
            out[:, i] = values[:, self.tags.index(p.target)] - x @ coef
        return out

    def describe(self) -> dict[str, object]:
        return {
            "pairs_used": [f"{p.target} <- {', '.join(p.inputs)}" for p in self.used],
            "pairs_skipped": self.skipped,
            "lags_s": self.lags,
        }


class PhysicsDetector:
    def __init__(self, config: PhysicsConfig, tags: list[str]) -> None:
        self.models = LagModels(config.pairs, config.lags, tags)
        self.scale: FloatArray | None = None

    def fit(self, fit: list[FloatArray], val: list[FloatArray]) -> None:
        self.models.fit(fit)
        stacked = np.concatenate([self.models.residuals(v) for v in val])
        stacked = stacked[np.isfinite(stacked).all(axis=1)]
        self.scale = np.maximum(stacked.std(axis=0), 1e-6)

    def score(self, values: FloatArray) -> FloatArray:
        if self.scale is None:
            raise RuntimeError("fit before score")
        return np.max(np.abs(self.models.residuals(values)) / self.scale, axis=1)

    def describe(self) -> dict[str, object]:
        return {
            "architecture": "lagged linear command->response and redundant-sensor checks, max |residual|/std",
            **self.models.describe(),
            "parameters": int(sum(c.size for c in self.models.coef)),
        }
