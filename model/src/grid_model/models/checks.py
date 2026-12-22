"""ADR 0029: one expected-value check per documented control relationship.

A controller is a fixed formula: how far its command moves over a few seconds follows from its setpoint and
its reading. So a check predicts that *change* from the inputs, not the level, which also depends on what
the controller has added up since long before the window. A command, setpoint or reading that has been
tampered with breaks the formula within seconds. Actuator and plant checks do the same for positions and
readings.

Every check gets its own alarm line: the largest error it made on normal days that its model had not seen.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field

import numpy as np
import numpy.typing as npt

from grid_model.config import CheckConfig, CheckSetConfig
from grid_model.models.base import FloatArray
from grid_model.scoring import causal_moving_average

_BATCH = 65_536


@dataclass(frozen=True)
class NormalFile:
    """One contiguous stretch of attack-free sensor values, and the file it came from."""

    file: str
    values: FloatArray


@dataclass(frozen=True)
class _Bound:
    """A check with its tags looked up as column numbers."""

    config: CheckConfig
    target: int
    inputs: list[int]
    lags: npt.NDArray[np.int64]

    @property
    def warmup(self) -> int:
        return max(int(self.lags.max()), self.config.change_s)

    def features(self, values: FloatArray, rows: npt.NDArray[np.int64]) -> FloatArray:
        """Each input now and at each lag, for each row. Reads nothing after the row."""
        return np.concatenate([values[:, c][rows[:, None] - self.lags] for c in self.inputs], axis=1)

    def start(self, values: FloatArray, rows: npt.NDArray[np.int64]) -> FloatArray:
        """What the prediction is added to: the target `change_s` ago, or 0 when the level is predicted."""
        k = self.config.change_s
        return values[rows - k, self.target] if k else np.zeros(rows.size)


@dataclass(frozen=True)
class _Line:
    """A fitted linear prediction and the range the target had in training."""

    mean: FloatArray
    scale: FloatArray  # infinite for an input that never moved, so it cannot contribute
    weights: FloatArray
    intercept: float
    low: float
    high: float


def _batches(first: int, stop: int, step: int = 1) -> Iterator[npt.NDArray[np.int64]]:
    rows = np.arange(first, stop, step, dtype=np.int64)
    for i in range(0, rows.size, _BATCH):
        yield rows[i : i + _BATCH]


@dataclass(frozen=True)
class _Sums:
    """What a ridge fit needs from one file. Sums of several files add up, so each file is read once."""

    n: int
    x: FloatArray
    y: float
    gram: FloatArray
    cross: FloatArray


def _sums(check: _Bound, values: FloatArray, centre: FloatArray, stride: int) -> _Sums:
    width = len(check.inputs) * check.lags.size
    n, y_sum = 0, 0.0
    x_sum, gram, cross = np.zeros(width), np.zeros((width, width)), np.zeros(width)
    for rows in _batches(check.warmup, values.shape[0], stride):
        x = check.features(values, rows) - centre
        y = values[rows, check.target] - check.start(values, rows)
        n += rows.size
        x_sum += x.sum(axis=0)
        y_sum += float(y.sum())
        gram += x.T @ x
        cross += x.T @ y
    return _Sums(n, x_sum, y_sum, gram, cross)


def _solve(parts: list[_Sums], centre: FloatArray, ridge: float, stops: tuple[float, float]) -> _Line:
    n = sum(p.n for p in parts)
    mean, y_mean = np.sum([p.x for p in parts], axis=0) / n, sum(p.y for p in parts) / n
    covariance = np.sum([p.gram for p in parts], axis=0) / n - np.outer(mean, mean)
    cross = np.sum([p.cross for p in parts], axis=0) / n - mean * y_mean
    variance = np.diag(covariance)
    moved = variance > 1e-12
    scale = np.where(moved, np.sqrt(np.where(moved, variance, 1.0)), np.inf)
    weights = np.linalg.solve(covariance / np.outer(scale, scale) + ridge * np.eye(mean.size), cross / scale)
    return _Line(mean + centre, scale, weights, y_mean, *stops)


def _error(check: _Bound, line: _Line, values: FloatArray, smooth_s: int) -> FloatArray:
    """|observed - expected|, averaged over the last `smooth_s` seconds; 0 until there is enough history."""
    out = np.zeros(values.shape[0])
    for rows in _batches(check.warmup, values.shape[0]):
        x = (check.features(values, rows) - line.mean) / line.scale
        expected = check.start(values, rows) + x @ line.weights + line.intercept
        observed = values[rows, check.target]
        # A valve at its stop cannot follow the formula any further, so nothing is expected beyond the
        # training range, unless the target itself went there: a new extreme is not an error by itself.
        low, high = np.minimum(line.low, observed), np.maximum(line.high, observed)
        out[rows] = observed - np.clip(expected, low, high)
    smooth = np.abs(causal_moving_average(out, smooth_s))
    smooth[: check.warmup + smooth_s] = 0.0
    return smooth


@dataclass
class CheckSet:
    """All checks of one plant. `ratios` is each check's error over its alarm line."""

    config: CheckSetConfig
    tags: list[str]
    checks: list[_Bound] = field(init=False)
    missing: list[str] = field(init=False)  # tags the checks ask for that this plant does not have
    skipped: list[str] = field(init=False)
    lines: list[_Line] = field(init=False, default_factory=lambda: [])
    limits: list[float] = field(init=False, default_factory=lambda: [])

    def __post_init__(self) -> None:
        self.checks, self.skipped = [], []
        wanted = {t for c in self.config.checks for t in (c.target, *c.inputs)}
        self.missing = sorted(wanted - set(self.tags))
        for c in self.config.checks:
            inputs = [self.tags.index(t) for t in c.inputs if t in self.tags]
            if c.target in self.tags and inputs:
                lags = np.array(self.config.lags_s, dtype=np.int64)
                self.checks.append(_Bound(c, self.tags.index(c.target), inputs, lags))
            else:
                self.skipped.append(c.name)
        if not self.checks:
            raise ValueError("no check has both its target and an input among the tags")

    @property
    def names(self) -> list[str]:
        return [c.config.name for c in self.checks]

    @property
    def loops(self) -> list[str]:
        return [c.config.loop for c in self.checks]

    def fit(self, normal: list[NormalFile]) -> None:
        """Alarm lines from files each model did not see, then the final models from every file."""
        cfg = self.config
        longest = max(c.warmup for c in self.checks) + cfg.smooth_s
        normal = [f for f in normal if f.values.shape[0] > longest]
        files = sorted({f.file for f in normal})
        if len(files) < 2:
            raise ValueError("needs at least two training files: lines are set on files left out of the fit")
        self.lines, self.limits = [], []
        for check in self.checks:
            # Centring first keeps the sums exact: raw tags reach 50,000, the changes that matter are below 1.
            centre = normal[0].values[:, check.inputs].mean(axis=0).repeat(check.lags.size)
            parts = [_sums(check, f.values, centre, cfg.fit_stride) for f in normal]
            # The stops come from every training file: a valve's travel is a fact about the valve. Otherwise a
            # file left out for using more of it would look like a fault.
            target = np.concatenate([f.values[:, check.target] for f in normal])
            stops = float(target.min()), float(target.max())
            worst = 0.0
            for left_out in files:
                seen = [p for p, f in zip(parts, normal, strict=True) if f.file != left_out]
                line = _solve(seen, centre, cfg.ridge, stops)
                for f in normal:
                    if f.file == left_out:
                        worst = max(worst, float(_error(check, line, f.values, cfg.smooth_s).max()))
            if worst <= 0.0:
                raise ValueError(f"{check.config.name}: the target never moved in training")
            self.limits.append(worst)
            self.lines.append(_solve(parts, centre, cfg.ridge, stops))

    def ratios(self, values: FloatArray) -> FloatArray:
        """(T, checks): error over the largest error on unseen normal data. Row t uses rows <= t."""
        if not self.lines:
            raise RuntimeError("fit before ratios")
        smooth = self.config.smooth_s
        columns = [
            _error(c, line, values, smooth) / limit
            for c, line, limit in zip(self.checks, self.lines, self.limits, strict=True)
        ]
        return np.column_stack(columns)

    def describe(self) -> dict[str, object]:
        return {
            "checks": [
                {
                    **c.config.model_dump(),
                    "inputs": [self.tags[i] for i in c.inputs],
                    "largest_normal_error": limit,
                    "weights": int(line.weights.size),
                }
                for c, line, limit in zip(self.checks, self.lines, self.limits, strict=True)
            ],
            "skipped": self.skipped,
            "missing_tags": self.missing,
        }
