"""ADR 0028: one small pair of models per documented control loop.

The controller model predicts the commands from the setpoint and the measured variable. The plant model
predicts the measured variable from the commands. An attack that moves one side of a loop without the other
leaves an error in that loop, even while every sensor on its own looks normal.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
import torch
from torch import nn

from grid_model.config import ControlLoop, LoopConfig, LoopNetworkConfig
from grid_model.models.base import FloatArray, max_normalised_residual, per_tag_scale
from grid_model.models.cnn import gather_windows, window_ends
from grid_model.models.training import fit_early_stopping, set_reproducible

_BATCH = 16_384


@dataclass(frozen=True)
class Link:
    """One prediction: `targets` now, from `history` over the past window and `current` this second."""

    name: str
    targets: list[int]
    history: list[int]
    current: list[int]


def links(loop: ControlLoop, tags: list[str], own_history: bool) -> list[Link]:
    """The loop's controller and plant models over the columns of `tags`; [] if a needed side is missing.

    Tags that never moved in training are not in `tags`. A constant setpoint is simply left out.
    """

    def columns(names: list[str]) -> list[int]:
        return [tags.index(n) for n in names if n in tags]

    setpoints, process, outputs = columns(loop.setpoints), columns([loop.process]), columns(loop.outputs)
    if not process or not outputs:
        return []
    asked = setpoints + process + columns(loop.controller_feed_forward)
    drivers = outputs + columns(loop.feed_forward)
    return [
        Link(f"{loop.name} controller", outputs, asked + (outputs if own_history else []), asked),
        Link(f"{loop.name} plant", process, drivers + (process if own_history else []), drivers),
    ]


def features(values: FloatArray, link: Link, rows: npt.NDArray[np.int64], window: int) -> FloatArray:
    """[1, history over t-window .. t-1, current at t] for each t in `rows`. Uses nothing after t."""
    past = gather_windows(values[:, link.history], rows, window).reshape(rows.size, -1)
    return np.concatenate([np.ones((rows.size, 1)), past, values[np.ix_(rows, link.current)]], axis=1)


def _batches(rows: npt.NDArray[np.int64]) -> Iterator[npt.NDArray[np.int64]]:
    for i in range(0, rows.size, _BATCH):
        yield rows[i : i + _BATCH]


class LinearLink:
    """Ridge regression, solved exactly from sums over batches, so all training rows are used."""

    def __init__(self, link: Link, window: int, ridge: float) -> None:
        self.link, self.window, self.ridge = link, window, ridge
        self.weights: FloatArray | None = None

    def fit(self, fit: list[FloatArray], val: list[FloatArray]) -> None:
        width = 1 + len(self.link.history) * self.window + len(self.link.current)
        gram, cross, count = np.zeros((width, width)), np.zeros((width, len(self.link.targets))), 0
        for values in fit:
            for rows in _batches(window_ends(values.shape[0], self.window, 1)):
                x = features(values, self.link, rows, self.window)
                gram += x.T @ x
                cross += x.T @ values[np.ix_(rows, self.link.targets)]
                count += rows.size
        penalty = np.full(width, self.ridge * count)
        penalty[0] = 0.0  # the intercept is free
        self.weights = np.linalg.solve(gram + np.diag(penalty), cross)

    def predict(self, x: FloatArray) -> FloatArray:
        if self.weights is None:
            raise RuntimeError("fit before predict")
        return x @ self.weights

    def describe(self) -> dict[str, object]:
        return {"parameters": 0 if self.weights is None else int(self.weights.size)}


class NeuralLink:
    """Two hidden layers over the same inputs as the linear form."""

    def __init__(self, link: Link, window: int, config: LoopNetworkConfig, seed: int) -> None:
        self.link, self.window, self.config, self.seed = link, window, config, seed
        torch.manual_seed(seed)
        width = 1 + len(link.history) * window + len(link.current)
        self.net = nn.Sequential(
            nn.Linear(width, config.hidden),
            nn.ReLU(),
            nn.Linear(config.hidden, config.hidden),
            nn.ReLU(),
            nn.Linear(config.hidden, len(link.targets)),
        )
        self.history: list[dict[str, float]] = []

    def _pairs(self, segments: list[FloatArray]) -> tuple[torch.Tensor, torch.Tensor]:
        segments = [s for s in segments if s.shape[0] > self.window]
        rows = [window_ends(s.shape[0], self.window, self.config.train_stride) for s in segments]
        x = [
            features(s, self.link, r, self.window).astype(np.float32)
            for s, r in zip(segments, rows, strict=True)
        ]
        y = [s[np.ix_(r, self.link.targets)].astype(np.float32) for s, r in zip(segments, rows, strict=True)]
        return torch.from_numpy(np.concatenate(x)), torch.from_numpy(np.concatenate(y))

    def _loss(self, x: torch.Tensor, y: torch.Tensor) -> float:
        self.net.eval()
        with torch.no_grad():
            parts = zip(x.split(_BATCH), y.split(_BATCH), strict=True)
            total = sum(float(nn.functional.mse_loss(self.net(a), b, reduction="sum")) for a, b in parts)
        return total / y.numel()

    def fit(self, fit: list[FloatArray], val: list[FloatArray]) -> None:
        set_reproducible(self.config.threads, self.seed)
        x, y = self._pairs(fit)
        vx, vy = self._pairs(val)

        def batch_loss(idx: torch.Tensor) -> torch.Tensor:
            return nn.functional.mse_loss(self.net(x[idx]), y[idx])

        self.history = fit_early_stopping(
            self.net,
            self.config,
            self.seed,
            x.shape[0],
            batch_loss,
            lambda: (self._loss(x, y), self._loss(vx, vy)),
        )

    def predict(self, x: FloatArray) -> FloatArray:
        self.net.eval()
        with torch.no_grad():
            return self.net(torch.from_numpy(x).float()).double().numpy()

    def describe(self) -> dict[str, object]:
        return {"parameters": sum(p.numel() for p in self.net.parameters()), "history": self.history}


class LoopDetector:
    def __init__(self, config: LoopConfig, seed: int, tags: list[str]) -> None:
        self.config = config
        found = {loop.name: links(loop, tags, config.own_history) for loop in config.loops}
        self.skipped = [name for name, pair in found.items() if not pair]
        self.models: list[LinearLink | NeuralLink] = [
            LinearLink(link, config.window, config.ridge)
            if config.network is None
            else NeuralLink(link, config.window, config.network, seed)
            for pair in found.values()
            for link in pair
        ]
        if not self.models:
            raise ValueError("no control loop has both its measured variable and an output among the tags")
        self.offset: FloatArray | None = None
        self.scale: FloatArray | None = None

    def residual(self, values: FloatArray) -> FloatArray:
        """Observed minus predicted, one column per predicted signal; NaN until the window has history."""
        columns: list[FloatArray] = []
        ready = window_ends(values.shape[0], self.config.window, 1)
        for model in self.models:
            out = np.full((values.shape[0], len(model.link.targets)), np.nan)
            for rows in _batches(ready):
                predicted = model.predict(features(values, model.link, rows, self.config.window))
                out[rows] = values[np.ix_(rows, model.link.targets)] - predicted
            columns.append(out)
        return np.concatenate(columns, axis=1)

    def fit(self, fit: list[FloatArray], val: list[FloatArray]) -> None:
        for model in self.models:
            model.fit(fit, val)
        residuals = [self.residual(v) for v in val]
        # Without its own past a prediction can sit a constant distance off. That is not an anomaly.
        self.offset = np.nanmean(np.concatenate(residuals), axis=0)
        self.scale = per_tag_scale(residuals)

    def score(self, values: FloatArray) -> FloatArray:
        if self.offset is None or self.scale is None:
            raise RuntimeError("fit before score")
        return max_normalised_residual(self.residual(values) - self.offset, self.scale)

    def describe(self) -> dict[str, object]:
        parts = {model.link.name: model.describe() for model in self.models}
        return {
            "architecture": "controller and plant model per control loop, max normalised residual",
            "form": "linear" if self.config.network is None else "neural",
            "own_history": self.config.own_history,
            "window": self.config.window,
            "loops_skipped": self.skipped,
            "parameters": sum(int(str(p["parameters"])) for p in parts.values()),
            "models": parts,
        }
