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


def events_at_candidates(scores: list[FloatArray], candidates: FloatArray) -> npt.NDArray[np.int64]:
    """`count_events(scores, c)` for every c at once, in O(n log n).

    In one segment, the number of runs above t = (points above t) - (adjacent pairs both above t).
    A pair is above t when its minimum is; pairs touching a NaN never join (NaN never alarms).
    """
    points = np.sort(np.concatenate([s[~np.isnan(s)] for s in scores]))
    pair_mins = [np.minimum(s[:-1], s[1:]) for s in scores if s.size > 1]
    pairs = np.concatenate(pair_mins) if pair_mins else np.array([])
    pairs = np.sort(pairs[~np.isnan(pairs)])
    above_points = points.size - np.searchsorted(points, candidates, side="right")
    above_pairs = pairs.size - np.searchsorted(pairs, candidates, side="right")
    return (above_points - above_pairs).astype(np.int64)


def threshold_for_false_alarm_rate(val_scores: list[FloatArray], target_per_day: float) -> float:
    """Stable threshold: the lowest validation score value t such that t **and every higher candidate** give
    at most `target_per_day` alarm events per day on validation. Alarms fire on scores strictly above t.

    The event count is not monotone in the threshold (raising it can split one long event into several),
    so "the lowest passing value" can sit on an island just below failing values, where a small drift
    would break the budget. The stable rule avoids that. Validation is assumed attack-free
    (HAI train files are normal operation).
    """
    finite = [s[~np.isnan(s)] for s in val_scores]
    candidates = np.unique(np.concatenate(finite)) if finite else np.array([])
    if candidates.size == 0:
        raise ValueError("no finite validation scores")
    days = sum(f.size for f in finite) / SECONDS_PER_DAY
    budget = int(np.floor(target_per_day * days))
    failing = np.flatnonzero(events_at_candidates(val_scores, candidates) > budget)
    # The highest candidate always passes (nothing is strictly above it).
    return float(candidates[failing[-1] + 1]) if failing.size else float(candidates[0])
