"""Layer: per-subsystem PCA (ADR 0013).

One PCA per process (P1 boiler, P2 turbine, P3 water treatment, P4 HIL, plus one group for every other tag). A
process is reconstructed from its own tags only, so normal behaviour elsewhere in the plant cannot explain an
attack away, and a small subsystem gets its own line instead of being diluted by the whole plant.
"""

from __future__ import annotations

import re

import numpy as np
from sklearn.decomposition import PCA

from grid_model.config import SubsystemConfig
from grid_model.models.base import FloatArray, max_normalised_residual, per_tag_scale

_PROCESS = re.compile(r"^(P\d+)_")
OTHER = "other"


def group_of(tag: str) -> str:
    m = _PROCESS.match(tag)
    return m.group(1) if m else OTHER


def groups(tags: list[str]) -> dict[str, list[int]]:
    """Group -> column indices. Groups of one tag are left out: PCA reconstructs one tag perfectly."""
    out: dict[str, list[int]] = {}
    for i, t in enumerate(tags):
        out.setdefault(group_of(t), []).append(i)
    return {g: idx for g, idx in sorted(out.items()) if len(idx) >= 2}


class SubsystemDetector:
    def __init__(self, config: SubsystemConfig, seed: int, tags: list[str]) -> None:
        self.config = config
        self.seed = seed
        self.groups = groups(tags)
        if not self.groups:
            raise ValueError("no subsystem has two or more varying tags")
        self.pcas: dict[str, PCA] = {}
        self.scales: dict[str, FloatArray] = {}
        self.norm: dict[str, float] = {}

    def _group_score(self, name: str, values: FloatArray) -> FloatArray:
        x = values[:, self.groups[name]]
        pca = self.pcas[name]
        residual = x - pca.inverse_transform(pca.transform(x))
        return max_normalised_residual(residual, self.scales[name])

    def fit(self, fit: list[FloatArray], val: list[FloatArray]) -> None:
        for name, idx in self.groups.items():
            pca = PCA(n_components=self.config.explained_variance, svd_solver="full", random_state=self.seed)
            pca.fit(np.concatenate([f[:, idx] for f in fit]))
            self.pcas[name] = pca
            self.scales[name] = per_tag_scale(
                [v[:, idx] - pca.inverse_transform(pca.transform(v[:, idx])) for v in val]
            )
            tail = np.concatenate([self._group_score(name, v) for v in val])
            self.norm[name] = float(max(np.quantile(tail, self.config.group_quantile), 1e-9))

    def group_scores(self, values: FloatArray) -> dict[str, FloatArray]:
        """Each group's score in units of its own train-tail quantile (for explanations and tests)."""
        if not self.norm:
            raise RuntimeError("fit before score")
        return {g: self._group_score(g, values) / self.norm[g] for g in self.groups}

    def score(self, values: FloatArray) -> FloatArray:
        return np.max(np.column_stack(list(self.group_scores(values).values())), axis=1)

    def describe(self) -> dict[str, object]:
        return {
            "architecture": "PCA per process (P1-P4, other); max over groups of score / train-tail quantile",
            "groups": {g: len(idx) for g, idx in self.groups.items()},
            "components": {g: int(p.n_components_) for g, p in self.pcas.items()},
            "group_norm": self.norm,
            "parameters": int(
                sum(np.asarray(p.components_).size + np.asarray(p.mean_).size for p in self.pcas.values())
            ),
        }
