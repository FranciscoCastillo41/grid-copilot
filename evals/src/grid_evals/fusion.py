"""Alarm rules: single detectors and the ADR 0007 hybrids, all causal (no future second is used).

Every alarm line is relative to a label-free *anchor*: the detector's stable 1-false-alarm/day threshold on
the attack-free train tail (ADR 0006 rule). A rule's parameters (multipliers `k`, window `W`, weight `w`)
are what calibration picks on labelled validation, and what transfers to a new dataset version.
"""

from __future__ import annotations

from typing import Annotated, Literal

import numpy as np
from grid_model.scoring import threshold_for_false_alarm_rate
from pydantic import BaseModel, ConfigDict, Field

from grid_evals.events import BoolArray, FloatArray, Track

TRIPWIRE = "pca"
CONFIRM = "cnn"
LOG_FLOOR = 1e-9


class _Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Single(_Rule):
    kind: Literal["single"] = "single"
    detector: str
    k: float


class Cascade(_Rule):
    """PCA alarms; the alarm is shown once the CNN has exceeded its own line within `window` s before the PCA
    alarm started, or at any second since. It then lasts as long as the PCA alarm."""

    kind: Literal["cascade"] = "cascade"
    k_tripwire: float
    k_confirm: float
    window: int


class And(_Rule):
    """Each detector's alarm is held for `window` s after it last fired; alarm while both are held."""

    kind: Literal["and"] = "and"
    k_tripwire: float
    k_confirm: float
    window: int


class Blend(_Rule):
    """`w*z(log PCA) + (1-w)*z(log CNN)`, z on the train tail; alarm above `anchor + ln k` (k x anchor on the
    exponential scale, so the same k grid applies)."""

    kind: Literal["blend"] = "blend"
    w: float
    k: float


class Layered(_Rule):
    """ADR 0013 k-of-n vote: layer i fires above `k x anchor_i`, each firing is held `window` s, and the alarm
    is on while at least `m` layers are held. One shared `k`: the anchors already equalise the layers."""

    kind: Literal["layered"] = "layered"
    layers: list[str] = Field(min_length=1)
    m: int = Field(ge=1)
    window: int = Field(ge=0)
    k: float


class LayeredGated(_Rule):
    """ADR 0015: the ADR 0013 vote, and at least one layer above its line now. The hold lets layers that fire
    a few seconds apart agree; the gate ends the alarm the second the last layer drops below its line."""

    kind: Literal["layered_gated"] = "layered_gated"
    layers: list[str] = Field(min_length=1)
    m: int = Field(ge=1)
    window: int = Field(ge=0)
    k: float


Rule = Annotated[Single | Cascade | And | Blend | Layered | LayeredGated, Field(discriminator="kind")]


class Anchors(BaseModel):
    """Label-free calibration from the train tail of the dataset version being scored."""

    model_config = ConfigDict(frozen=True)
    threshold: dict[str, float]  # detector -> stable 1 FA/day threshold on the train tail
    log_mean: dict[str, float]
    log_std: dict[str, float]


def _finite_log(s: FloatArray) -> FloatArray:
    return np.log(np.maximum(s, LOG_FLOOR))


def compute_anchors(tail: list[Track], thresholds: dict[str, float]) -> Anchors:
    mean: dict[str, float] = {}
    std: dict[str, float] = {}
    for name in thresholds:
        logs = np.concatenate([_finite_log(t.scores[name]) for t in tail])
        logs = logs[np.isfinite(logs)]
        mean[name] = float(logs.mean())
        std[name] = float(max(logs.std(), 1e-12))
    return Anchors(threshold=dict(thresholds), log_mean=mean, log_std=std)


def blend_score(track: Track, w: float, anchors: Anchors) -> FloatArray:
    def z(name: str) -> FloatArray:
        return (_finite_log(track.scores[name]) - anchors.log_mean[name]) / anchors.log_std[name]

    if w == 1.0:  # a zero weight must not let the other detector's warm-up NaN through
        return z(TRIPWIRE)
    if w == 0.0:
        return z(CONFIRM)
    return w * z(TRIPWIRE) + (1 - w) * z(CONFIRM)


def blend_anchor(tail: list[Track], w: float, anchors: Anchors, target_per_day: float = 1.0) -> float:
    return threshold_for_false_alarm_rate([blend_score(t, w, anchors) for t in tail], target_per_day)


def above(scores: FloatArray, line: float) -> BoolArray:
    """NaN (no score yet) never alarms."""
    return np.nan_to_num(scores, nan=-np.inf) > line


def held(mask: BoolArray, window: int) -> BoolArray:
    """True at t if `mask` was True at any second in [t - window, t]."""
    if window == 0:
        return mask
    c = np.concatenate([[0], np.cumsum(mask)])
    t = np.arange(mask.shape[0])
    return (c[t + 1] - c[np.maximum(t - window, 0)]) > 0


def cascade(trip: BoolArray, confirm: BoolArray, window: int) -> BoolArray:
    n = trip.shape[0]
    padded = np.concatenate([[False], trip, [False]]).astype(np.int8)
    d = np.diff(padded)
    starts = np.flatnonzero(d == 1)
    stops = np.flatnonzero(d == -1)  # exclusive
    # next_true[i] = first j >= i with confirm[j], else n.
    idx = np.where(confirm, np.arange(n), n)
    next_true = np.concatenate([np.minimum.accumulate(idx[::-1])[::-1], [n]])
    u = next_true[np.maximum(starts - window, 0)]
    ok = u < stops
    begin = np.maximum(starts[ok], u[ok])
    diff = np.zeros(n + 1, dtype=np.int64)
    np.add.at(diff, begin, 1)
    np.add.at(diff, stops[ok], -1)
    return np.cumsum(diff[:-1]) > 0


def layered_score(track: Track, layers: list[str], m: int, anchors: Anchors) -> FloatArray:
    """The m-th largest of `score_i / anchor_i`: above k exactly when the vote with window 0 fires. NaN where
    fewer than m layers have a score yet. With a hold (window > 0) the rule's alarms are not a threshold on
    this score, so reports label its AUROC as that of the unheld vote statistic."""
    ratios = np.column_stack(
        [np.nan_to_num(track.scores[d], nan=-np.inf) / anchors.threshold[d] for d in layers]
    )
    mth = -np.sort(-ratios, axis=1)[:, m - 1]
    return np.where(np.isfinite(mth), mth, np.nan)


def vote(
    track: Track, layers: list[str], m: int, window: int, k: float, anchors: Anchors, *, gated: bool
) -> BoolArray:
    """At least `m` layers fired within the last `window` s; if `gated`, also at least one is firing now."""
    votes = np.zeros(len(track), dtype=np.int64)
    now = np.zeros(len(track), dtype=np.bool_)
    for d in layers:
        firing = above(track.scores[d], k * anchors.threshold[d])
        votes += held(firing, window)
        now |= firing
    return (votes >= m) & now if gated else votes >= m


def alarm(rule: Rule, track: Track, anchors: Anchors, blend_line: float | None = None) -> BoolArray:
    """Alarm mask of `rule` on one track. Blend needs its anchor (`blend_anchor`) for the rule's `w`."""
    th = anchors.threshold
    match rule:
        case Single(detector=d, k=k):
            return above(track.scores[d], k * th[d])
        case Cascade(k_tripwire=kp, k_confirm=kc, window=w):
            return cascade(
                above(track.scores[TRIPWIRE], kp * th[TRIPWIRE]),
                above(track.scores[CONFIRM], kc * th[CONFIRM]),
                w,
            )
        case And(k_tripwire=kp, k_confirm=kc, window=w):
            return held(above(track.scores[TRIPWIRE], kp * th[TRIPWIRE]), w) & held(
                above(track.scores[CONFIRM], kc * th[CONFIRM]), w
            )
        case Blend(w=w, k=k):
            if blend_line is None:
                raise ValueError("blend rule needs its train-tail anchor")
            return above(blend_score(track, w, anchors), blend_line + float(np.log(k)))
        case Layered(layers=layers, m=m, window=w, k=k):
            return vote(track, layers, m, w, k, anchors, gated=False)
        case LayeredGated(layers=layers, m=m, window=w, k=k):
            return vote(track, layers, m, w, k, anchors, gated=True)


def rule_score(rule: Rule, track: Track, anchors: Anchors) -> FloatArray | None:
    """A continuous score for AUROC/AUPRC, where the rule has one."""
    match rule:
        case Single(detector=d):
            return track.scores[d]
        case Blend(w=w):
            return blend_score(track, w, anchors)
        case Layered(layers=layers, m=m) | LayeredGated(layers=layers, m=m):
            return layered_score(track, layers, m, anchors)
        case _:
            return None
