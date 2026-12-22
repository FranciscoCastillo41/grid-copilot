"""The five arms of ADR 0027: static PCA, temperature models, siblings, naive relearning, guarded relearning.

Everything here is in rows of one 10-minute clock. A score is in units of its model's alarm anchor, before the
10-row smoothing that `hot.py` applies.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable
from dataclasses import dataclass, replace

import numpy as np
import numpy.typing as npt
from grid_model.config import PCAConfig
from grid_model.data import Normaliser, Segment, varying_tags
from grid_model.models.pca import PCADetector
from grid_model.scoring import SECONDS_PER_DAY, causal_moving_average, threshold_for_false_alarm_rate

from grid_evals.hot_data import ANGLES, OPERATING, BoolArray, Farm, Float32Array, FloatArray, IntArray

DAY = 144
YEAR = 365 * DAY
SEED = 7
SMOOTH_ROWS = 10
RIDGE = 1e-4  # penalty per training row, on standardised inputs
LAGS = (6, 36)  # one and six hours: a gearbox does not cool the moment the wind drops
BLOCK_DAYS, CALIBRATE_EVERY = 10, 5
MIN_FIT, MIN_CALIBRATION = 5000, 500
MAX_MISSING = 0.05
GAP = 60 * DAY  # guarded: the newest rows that relearning may not see
NEWEST = 30 * DAY
MIN_NEWEST = DAY
MIN_SIBLINGS = 3


@dataclass(frozen=True)
class Copy:
    """A slow fault added to one turbine: `size` degrees on `target`, climbing evenly over [start, stop)."""

    turbine: int
    target: int
    size: float
    start: int
    stop: int

    def ramp(self, t: IntArray) -> FloatArray:
        """The added degrees on rows `t`. Nothing is simulated past `stop`."""
        return np.where(t < self.start, 0.0, self.size * (t - self.start + 1) / (self.stop - self.start))


@dataclass(frozen=True)
class Inputs:
    """What the temperature arms need: [time, turbine, ...], NaN where a turbine was not running."""

    x: Float32Array
    y: Float32Array
    siblings: IntArray  # [turbine, 6]


@dataclass(frozen=True)
class Notice:
    turbine: int
    row: int
    targets: tuple[int, ...]


@dataclass(frozen=True)
class ArmScores:
    base: FloatArray  # [time, turbine]
    copies: list[FloatArray]  # rows [start, stop) of each copy
    notices: list[Notice]
    copy_notices: list[list[Notice]]


def operating_inputs(farm: Farm) -> Float32Array:
    """Wind, power, speed, pitch and ambient: now, over the last hour and six hours, and all of it squared."""
    parts: list[FloatArray] = []
    for tag in OPERATING:
        now = farm.column(tag).astype(np.float64)
        lagged = [
            np.column_stack([causal_moving_average(now[:, i], lag) for i in range(now.shape[1])])
            for lag in LAGS
        ]
        parts += [now, *lagged]
    stacked = np.stack([*parts, *(p**2 for p in parts)], axis=2).astype(np.float32)
    stacked[~farm.running] = np.nan
    return stacked


def temperatures(farm: Farm, tags: list[str]) -> Float32Array:
    y = farm.values[:, :, [farm.tags.index(t) for t in tags]].copy()
    y[~farm.running] = np.nan
    return y


def split_window(first: int, last: int) -> tuple[BoolArray, list[slice]]:
    """Every fifth 10-day block calibrates, less a day at each edge; the rest fits. Both see every season."""
    days = np.arange(last - first) // DAY
    fit = days // BLOCK_DAYS % CALIBRATE_EVERY != CALIBRATE_EVERY - 1
    blocks: list[slice] = []
    size = BLOCK_DAYS * DAY
    for start in range((CALIBRATE_EVERY - 1) * size, last - first, CALIBRATE_EVERY * size):
        stop = min(start + size, last - first)
        if stop - start > 2 * DAY:
            blocks.append(slice(start + DAY, stop - DAY))
    return fit, blocks


@dataclass(frozen=True)
class Ridge:
    mean: FloatArray
    std: FloatArray
    weights: FloatArray  # [1 + inputs, targets]; NaN for a target this turbine does not report

    def residual(self, x: Float32Array, y: npt.NDArray[np.floating]) -> FloatArray:
        z = (x - self.mean) / self.std
        return y - (z @ self.weights[1:] + self.weights[0])


def fit_ridge(x: Float32Array, y: npt.NDArray[np.floating]) -> Ridge | None:
    ready = np.isfinite(x).all(axis=1)
    x64, y64 = x[ready].astype(np.float64), y[ready].astype(np.float64)
    if x64.shape[0] < MIN_FIT:
        return None
    reported = np.isfinite(y64).mean(axis=0) >= 1 - MAX_MISSING
    if not reported.any():
        return None
    complete = np.isfinite(y64[:, reported]).all(axis=1)
    x64, y64 = x64[complete], y64[complete][:, reported]
    if x64.shape[0] < MIN_FIT:
        return None
    mean, std = x64.mean(axis=0), np.maximum(x64.std(axis=0), 1e-6)
    z, centre = (x64 - mean) / std, y64.mean(axis=0)
    gram = z.T @ z + np.eye(z.shape[1]) * RIDGE * z.shape[0]
    weights = np.full((z.shape[1] + 1, y.shape[1]), np.nan)
    weights[0, reported] = centre
    weights[1:, reported] = np.linalg.solve(gram, z.T @ (y64 - centre))
    return Ridge(mean, std, weights)


def sibling_median(residuals: npt.NDArray[np.floating]) -> FloatArray:
    """Median over axis 1 ([time, sibling, target]) of the siblings running then; NaN under 3 of them."""
    ordered = np.sort(residuals, axis=1)  # NaN sorts last
    count = np.isfinite(residuals).sum(axis=1)
    low = np.take_along_axis(ordered, np.maximum((count - 1) // 2, 0)[:, None], axis=1)[:, 0]
    high = np.take_along_axis(ordered, np.minimum(count // 2, residuals.shape[1] - 1)[:, None], axis=1)[:, 0]
    return np.where(count >= MIN_SIBLINGS, (low + high) / 2, np.nan)


@dataclass(frozen=True)
class Calibration:
    scale: FloatArray
    anchor: float

    def relative(self, residual: FloatArray) -> FloatArray:
        """The worst temperature's error in spreads, per anchor. NaN where no temperature has a value."""
        return np.fmax.reduce(np.abs(residual) / self.scale, axis=1) / self.anchor


def anchor_of(scores: list[FloatArray]) -> float:
    """The line that gives one alarm a day on calibration rows (`threshold_for...` counts seconds)."""
    smoothed = [causal_moving_average(s, SMOOTH_ROWS) for s in scores]
    return threshold_for_false_alarm_rate(smoothed, SECONDS_PER_DAY / DAY)


def calibrate(blocks: list[FloatArray]) -> Calibration | None:
    """`blocks`: a model's errors on each calibration block, [time, target]."""
    rows = np.concatenate(blocks)
    enough = np.isfinite(rows).sum(axis=0) >= MIN_CALIBRATION
    if not enough.any():
        return None
    scale = np.full(rows.shape[1], np.nan)
    scale[enough] = np.maximum(np.nanstd(rows[:, enough], axis=0), 1e-6)
    unit = Calibration(scale, 1.0)
    return Calibration(scale, anchor_of([unit.relative(b) for b in blocks]))


def _fit_window(
    data: Inputs, turbine: int, first: int, last: int, y: npt.NDArray[np.floating]
) -> Ridge | None:
    fit, _ = split_window(first, last)
    return fit_ridge(data.x[first:last, turbine][fit], y[fit])


def _residuals(data: Inputs, models: list[Ridge | None], rows: slice | IntArray) -> FloatArray:
    """[time, turbine, target]: each turbine's own error under its own model."""
    y = data.y[rows]
    out = np.full(y.shape, np.nan)
    for i, model in enumerate(models):
        if model is not None:
            out[:, i] = model.residual(data.x[rows, i], y[:, i])
    return out


def static_arms(data: Inputs, copies: list[Copy], train: slice) -> dict[str, ArmScores]:
    """Arms B and C: one fit per turbine on the training year, without and with the siblings' median."""
    turbines = range(data.y.shape[1])
    models = [_fit_window(data, i, train.start, train.stop, data.y[train, i]) for i in turbines]
    own = _residuals(data, models, slice(None))
    _, blocks = split_window(train.start, train.stop)
    out: dict[str, ArmScores] = {}
    for arm in ("B", "C"):
        base = np.full(data.y.shape[:2], np.nan)
        copied: list[FloatArray] = [np.empty(0)] * len(copies)
        for i in turbines:
            residual = own[:, i].copy()
            if arm == "C":
                residual -= sibling_median(own[:, data.siblings[i]])
            calibration = calibrate([residual[train][b] for b in blocks])
            if calibration is not None:
                base[:, i] = calibration.relative(residual)
            for j, copy in enumerate(copies):
                if copy.turbine != i:
                    continue
                part = residual[copy.start : copy.stop].copy()
                part[:, copy.target] += copy.ramp(np.arange(copy.start, copy.stop))
                copied[j] = (
                    np.full(part.shape[0], np.nan) if calibration is None else calibration.relative(part)
                )
        out[arm] = ArmScores(base, copied, [], [[] for _ in copies])
    return out


@dataclass(frozen=True)
class State:
    """One turbine's current model, and the reference that a person last accepted."""

    model: Ridge
    calibration: Calibration
    reference: Ridge
    reference_scale: FloatArray
    pending: bool = False  # a review notice is out; the person answers at the next monthly step


@dataclass(frozen=True)
class Step:
    state: State
    refitted: bool
    accepted: bool
    flagged: tuple[int, ...]


def monthly_step(state: State, candidate: Ridge | None, newest: FloatArray, budget: float | None) -> Step:
    """Item 4 for one turbine and month. `newest`: the reference's sibling-corrected errors on the newest
    30 days of candidate rows. `budget` None: naive relearning, which always refits.
    """
    if candidate is None:
        return Step(state, False, False, ())
    if budget is None:
        return Step(replace(state, model=candidate), True, False, ())
    if state.pending:
        return Step(replace(state, model=candidate, reference=candidate, pending=False), True, True, ())
    seen = np.isfinite(newest).sum(axis=0) >= MIN_NEWEST
    if not seen.any():
        return Step(state, False, False, ())
    shift = np.zeros(newest.shape[1])
    shift[seen] = np.abs(np.nanmean(newest[:, seen], axis=0)) / state.reference_scale[seen]
    over = tuple(np.flatnonzero(shift > budget).tolist())
    if over:
        return Step(replace(state, pending=True), False, False, over)
    return Step(replace(state, model=candidate), True, False, ())


def _recalibrated(step: Step, calibration: Calibration | None) -> State | None:
    if calibration is None:
        return None
    state = replace(step.state, calibration=calibration)
    return replace(state, reference_scale=calibration.scale) if step.accepted else state


def _with_ramp(data: Inputs, copy: Copy, rows: IntArray) -> FloatArray:
    y = data.y[rows, copy.turbine].astype(np.float64)
    y[:, copy.target] += copy.ramp(rows)
    return y


def relearning_arm(
    data: Inputs, copies: list[Copy], train: slice, months: list[int], budget: float | None
) -> ArmScores:
    """Arms D (`budget` None) and E: siblings as in C, refitted at each month's first row on 12 months.

    `months` holds the first row of every month to score, then the end of the last one. The siblings of a copy
    are the untouched turbines.
    """
    turbines = data.y.shape[1]
    gap = 0 if budget is None else GAP
    base = np.full(data.y.shape[:2], np.nan)
    copied = [np.full(c.stop - c.start, np.nan) for c in copies]
    notices: list[Notice] = []
    copy_notices: list[list[Notice]] = [[] for _ in copies]
    running: dict[int, State] = {}  # copy -> its own state while its ramp climbs

    # The start: arm C's models.
    _, blocks = split_window(train.start, train.stop)
    models = [_fit_window(data, i, train.start, train.stop, data.y[train, i]) for i in range(turbines)]
    own = _residuals(data, models, train)
    states: list[State | None] = []
    for i, model in enumerate(models):
        errors = own[:, i] - sibling_median(own[:, data.siblings[i]])
        calibration = calibrate([errors[b] for b in blocks])
        states.append(
            None
            if model is None or calibration is None
            else State(model, calibration, model, calibration.scale)
        )

    for month, end in itertools.pairwise(months):
        last = month - gap
        first = last - YEAR
        before = list(states)
        active = [j for j, c in enumerate(copies) if c.start < end and c.stop > month]
        for j in active:
            begun = before[copies[j].turbine]
            if j not in running and begun is not None:
                running[j] = begun
        copy_before = dict(running)
        steps: dict[int, Step] = {}
        copy_steps: dict[int, Step] = {}
        if first >= train.start:
            references = _residuals(
                data, [s.reference if s else None for s in before], slice(last - NEWEST, last)
            )
            for i, state in enumerate(before):
                if state is None:
                    continue
                newest = references[:, i] - sibling_median(references[:, data.siblings[i]])
                candidate = _fit_window(data, i, first, last, data.y[first:last, i])
                steps[i] = monthly_step(state, candidate, newest, budget)
                states[i] = steps[i].state
                if steps[i].flagged:
                    notices.append(Notice(i, month, steps[i].flagged))
            for j in active:
                if j not in running:
                    continue
                copy, i = copies[j], copies[j].turbine
                y = _with_ramp(data, copy, np.arange(first, last))
                newest = running[j].reference.residual(data.x[last - NEWEST : last, i], y[-NEWEST:])
                newest = newest - sibling_median(references[:, data.siblings[i]])
                candidate = _fit_window(data, i, first, last, y)
                copy_steps[j] = monthly_step(running[j], candidate, newest, budget)
                running[j] = copy_steps[j].state
                if copy_steps[j].flagged:
                    copy_notices[j].append(Notice(i, month, copy_steps[j].flagged))

        # Scores for this month, and calibration of whatever was refitted, against the siblings' models now.
        _, blocks = split_window(first, last)
        parts = [np.arange(first + b.start, first + b.stop) for b in blocks] if steps else []
        rows = np.concatenate([*parts, np.arange(month, end)])
        cuts = np.cumsum([p.size for p in parts])
        own = _residuals(data, [s.model if s else None for s in states], rows)
        medians = {i: sibling_median(own[:, data.siblings[i]]) for i in range(turbines) if states[i]}
        for i, state in enumerate(states):
            if state is None:
                continue
            *calibration, now = np.split(own[:, i] - medians[i], cuts)
            if i in steps and steps[i].refitted:
                refreshed = _recalibrated(steps[i], calibrate(calibration))
                states[i] = refreshed or before[i]
                if refreshed is None:
                    continue  # no usable calibration rows: no score this month, and the old model stays
                state = refreshed
            base[month:end, i] = state.calibration.relative(now)
        for j in active:
            if j not in running:
                continue
            copy = copies[j]
            errors = running[j].model.residual(data.x[rows, copy.turbine], _with_ramp(data, copy, rows))
            *calibration, now = np.split(errors - medians[copy.turbine], cuts)
            if j in copy_steps and copy_steps[j].refitted:
                refreshed = _recalibrated(copy_steps[j], calibrate(calibration))
                running[j] = refreshed or copy_before[j]
                if refreshed is None:
                    continue
            a, b = max(copy.start, month), min(copy.stop, end)
            copied[j][a - copy.start : b - copy.start] = running[j].calibration.relative(now)[
                a - month : b - month
            ]
    return ArmScores(base, copied, notices, copy_notices)


def pca_arm(farm: Farm, targets: list[str], copies: list[Copy], train: slice, config: PCAConfig) -> ArmScores:
    """Arm A: ADR 0026's detector on every `_mean` field, one fit per turbine on the training year."""
    fit, blocks = split_window(train.start, train.stop)
    base = np.full(farm.running.shape, np.nan)
    copied = [np.full(c.stop - c.start, np.nan) for c in copies]
    for i in range(len(farm.turbines)):
        values = farm.values[:, i].astype(np.float64)
        values[~farm.running[:, i]] = np.nan
        seen = np.isfinite(values[train][farm.running[train, i]])
        if seen.shape[0] < MIN_FIT:
            continue
        reported = [
            t for t, share in zip(farm.tags, seen.mean(axis=0), strict=True) if share >= 1 - MAX_MISSING
        ]
        tags = [f"{t}{part}" for t in reported for part in (("_sin", "_cos") if t in ANGLES else ("",))]

        def matrix(rows: FloatArray, reported: list[str] = reported) -> FloatArray:
            columns: list[FloatArray] = []
            for tag in reported:
                x = rows[:, farm.tags.index(tag)]
                columns += [np.sin(np.radians(x)), np.cos(np.radians(x))] if tag in ANGLES else [x]
            return np.column_stack(columns)

        window = matrix(values[train])
        complete = np.isfinite(window).all(axis=1)
        fit_rows = window[fit & complete]
        if fit_rows.shape[0] < MIN_FIT:
            continue
        kept = varying_tags([Segment("fit", np.arange(fit_rows.shape[0]), fit_rows, None)], tags)
        columns = [tags.index(t) for t in kept]
        norm = Normaliser.fit(
            [Segment("fit", np.arange(fit_rows.shape[0]), fit_rows[:, columns], None)], kept
        )
        calibration = [norm.transform(window[b][complete[b]][:, columns]) for b in blocks]
        if sum(c.shape[0] for c in calibration) < MIN_CALIBRATION:
            continue
        detector = PCADetector(config, SEED)
        detector.fit([norm.transform(fit_rows[:, columns])], [c for c in calibration if c.shape[0]])

        def score(
            rows: FloatArray,
            matrix: Callable[[FloatArray], FloatArray] = matrix,
            columns: list[int] = columns,
            norm: Normaliser = norm,
            detector: PCADetector = detector,
        ) -> FloatArray:
            x = matrix(rows)[:, columns]
            usable = np.isfinite(x).all(axis=1)
            out = np.full(rows.shape[0], np.nan)
            if usable.any():
                out[usable] = detector.score(norm.transform(x[usable]))
            return out

        raw = score(values)
        anchor = anchor_of([raw[train][b] for b in blocks])
        base[:, i] = raw / anchor
        for j, copy in enumerate(copies):
            if copy.turbine == i:
                rows = values[copy.start : copy.stop].copy()
                rows[:, farm.tags.index(targets[copy.target])] += copy.ramp(np.arange(copy.start, copy.stop))
                copied[j] = score(rows) / anchor
    return ArmScores(base, copied, [], [[] for _ in copies])
