"""Turn raw per-second scores into alarms, and pick the alarm threshold on validation data only."""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]

SECONDS_PER_DAY = 86_400


def causal_moving_average(scores: FloatArray, window: int) -> FloatArray:
    """Trailing mean over the last `window` seconds (fewer at the start). Uses no future values.

    NaN entries (no score yet, e.g. a forecaster's warm-up) stay NaN and are excluded from later means.
    """
    if window < 1:
        raise ValueError("window must be >= 1")
    valid = ~np.isnan(scores)
    filled = np.where(valid, scores, 0.0)
    csum = np.concatenate([[0.0], np.cumsum(filled)])
    ccount = np.concatenate([[0], np.cumsum(valid)])
    idx = np.arange(scores.shape[0])
    lo = np.maximum(idx + 1 - window, 0)
    total = csum[idx + 1] - csum[lo]
    count = ccount[idx + 1] - ccount[lo]
    out = np.full(scores.shape, np.nan)
    np.divide(total, count, out=out, where=valid & (count > 0))
    return out


def runs(mask: BoolArray) -> list[tuple[int, int]]:
    """Half-open [start, stop) ranges where `mask` is True."""
    padded = np.concatenate([[False], mask, [False]]).astype(np.int8)
    d = np.diff(padded)
    starts = np.flatnonzero(d == 1)
    stops = np.flatnonzero(d == -1)
    return list(zip(starts.tolist(), stops.tolist(), strict=True))


def count_events(scores: list[FloatArray], threshold: float) -> int:
    """Alarm events (maximal runs above threshold) across independent segments. NaN never alarms."""
    return sum(len(runs(np.nan_to_num(s, nan=-np.inf) > threshold)) for s in scores)


def threshold_for_false_alarm_rate(val_scores: list[FloatArray], target_per_day: float) -> float:
    """Lowest threshold whose alarm-event rate on (normal) validation data is at most `target_per_day`.

    Candidates are the distinct validation score values; the threshold alarms on scores strictly above it.
    Event count is not monotone in the threshold, so every candidate is checked from low to high on a
    coarse grid, then refined. Validation is assumed to be attack-free (HAI train files are normal operation).
    """
    finite = np.concatenate([s[~np.isnan(s)] for s in val_scores])
    if finite.size == 0:
        raise ValueError("no finite validation scores")
    days = sum(int(np.sum(~np.isnan(s))) for s in val_scores) / SECONDS_PER_DAY
    budget = int(np.floor(target_per_day * days))
    candidates = np.unique(finite)
    # Coarse pass over quantiles, then exact search between the last failing and first passing candidate.
    grid = np.unique(np.quantile(candidates, np.linspace(0.0, 1.0, 513), method="lower"))
    lo_value = -np.inf
    for value in grid:
        if count_events(val_scores, float(value)) <= budget:
            hi_index = int(np.searchsorted(candidates, value))
            lo_index = int(np.searchsorted(candidates, lo_value, side="right"))
            for c in candidates[lo_index : hi_index + 1]:
                if count_events(val_scores, float(c)) <= budget:
                    return float(c)
        lo_value = float(value)
    return float(candidates[-1])
