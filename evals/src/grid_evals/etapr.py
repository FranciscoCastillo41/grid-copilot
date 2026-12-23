"""eTaPR: enhanced time-series aware precision and recall (Hwang et al., ACM SAC '22).

A vectorised re-implementation of the reference code (github.com/saurf4ng/eTaPR, `eTaPR_pkg/etapr.py`,
commit af9e7ae). `tests/test_etapr.py` checks it against a line-by-line port of that code, not against the
code itself (see "Known limits" in `evals/README.md`). The reference loops over every (anomaly, prediction)
pair in Python, which is too slow to score thousands of threshold candidates.

Definitions, for anomalies A_i and predictions P_j as inclusive index ranges:

- overlap[i, j] = |A_i & P_j| + decaying weights of P_j over A_i's ambiguous tail (δ*|A_i| s after it).
- Pruning, repeated until stable: an anomaly covered by less than θr of its length (but more than 0)
  is dropped from every prediction's credit; a prediction lying less than θp inside anomalies (but more
  than 0) is dropped from every anomaly's credit.
- eTaR = mean over anomalies of d*(1 + p)/2, with p = min(1, covered fraction) and d = [covered >= θr].
- eTaP = the same per prediction (d = [inside fraction >= θp]), weighted by sqrt(prediction length).

eTaPR is local: an anomaly and a prediction interact only if they overlap. So it can be computed per
contiguous track and the per-item scores pooled, which is what `ItemScores` carries.
"""

# Derived from eTaPR, whose licence is:
#
# MIT License
#
# Copyright (c) 2021 hws23
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

BoolArray = npt.NDArray[np.bool_]
IntArray = npt.NDArray[np.int64]
FloatArray = npt.NDArray[np.float64]

THETA_P = 0.5
THETA_R = 0.1
DELTA = 0.0


def ranges(mask: BoolArray) -> IntArray:
    """Inclusive [first, last] index pairs of the True runs of `mask`, shape (n, 2)."""
    padded = np.concatenate([[False], mask, [False]]).astype(np.int8)
    d = np.diff(padded)
    starts = np.flatnonzero(d == 1)
    stops = np.flatnonzero(d == -1) - 1
    return np.stack([starts, stops], axis=1).astype(np.int64)


@dataclass(frozen=True)
class ItemScores:
    """Per-anomaly and per-prediction eTaPR terms of one track. Pool tracks with `pool`."""

    anomaly_detected: BoolArray  # (n_a,)
    anomaly_portion: FloatArray  # (n_a,) min(1, covered fraction) after pruning
    prediction_length: IntArray  # (n_p,)
    prediction_correct: BoolArray  # (n_p,)
    prediction_portion: FloatArray  # (n_p,) fraction inside anomalies (+ ambiguous tails) after pruning

    @property
    def anomaly_score(self) -> FloatArray:
        return self.anomaly_detected * (1.0 + self.anomaly_portion) / 2.0

    @property
    def prediction_score(self) -> FloatArray:
        return self.prediction_correct * (1.0 + self.prediction_portion) / 2.0

    @property
    def prediction_weight(self) -> FloatArray:
        return np.sqrt(self.prediction_length.astype(np.float64))


@dataclass(frozen=True)
class ETaPR:
    precision: float
    recall: float
    f1: float
    recall_detection: float  # share of anomalies detected (eTaR_d)
    precision_detection: float  # sqrt-length-weighted share of correct predictions (eTaP_d)
    false_predictions: int  # predictions not counted correct (the reference's "N False Alarm")


def _ambiguous(anomalies: IntArray, delta: float) -> IntArray:
    """The reference's ambiguous tail after each anomaly, clipped before the next one; (-2, -1) if none."""
    out = np.full_like(anomalies, -1)
    out[:, 0] = -2
    for i, (first, last) in enumerate(anomalies.tolist()):
        start = last + 1
        end = start + int(delta * (last - first))
        if i + 1 < len(anomalies) and end > anomalies[i + 1, 0]:
            end = int(anomalies[i + 1, 0]) - 1
        if start <= end:
            out[i] = (start, end)
    return out


def _decay_sums(ambiguous: IntArray, predictions: IntArray) -> FloatArray:
    """Sum of the reference's decaying weight 1/(1+e^v), v from -6 to 6 across the tail, over each overlap.

    Summed point by point in the reference's order with `math.exp`, so a prediction that lies exactly on the
    theta_p boundary is judged the same way (a cumulative-sum difference can land one ulp below it). Only used
    when delta > 0; the headline setting is delta = 0.
    """
    out = np.zeros((ambiguous.shape[0], predictions.shape[0]))
    for i, (first, last) in enumerate(ambiguous.tolist()):
        if not first < last:  # the reference scores a tail only if it has at least two points
            continue
        for j, (p_first, p_last) in enumerate(predictions.tolist()):
            total = 0.0
            for t in range(max(first, p_first), min(last, p_last) + 1):
                total += 1 / (1 + math.exp(-6.0 + (t - first) * 12 / (last - first)))
            out[i, j] = total
    return out


def item_scores(
    anomalies: IntArray,
    predictions: IntArray,
    theta_p: float = THETA_P,
    theta_r: float = THETA_R,
    delta: float = DELTA,
) -> ItemScores:
    """eTaPR terms for one track. `anomalies` and `predictions` are sorted, disjoint inclusive ranges."""
    n_a, n_p = anomalies.shape[0], predictions.shape[0]
    a_len = (anomalies[:, 1] - anomalies[:, 0] + 1).astype(np.float64)
    p_len = predictions[:, 1] - predictions[:, 0] + 1
    if n_a == 0 or n_p == 0:
        return ItemScores(
            np.zeros(n_a, dtype=np.bool_),
            np.zeros(n_a),
            p_len.astype(np.int64),
            np.zeros(n_p, dtype=np.bool_),
            np.zeros(n_p),
        )
    lo = np.maximum(anomalies[:, None, 0], predictions[None, :, 0])
    hi = np.minimum(anomalies[:, None, 1], predictions[None, :, 1])
    overlap = np.maximum(hi - lo + 1, 0).astype(np.float64)
    if delta > 0:
        overlap += _decay_sums(_ambiguous(anomalies, delta), predictions)

    kept = overlap.copy()
    while True:
        tar = kept.sum(axis=1) / a_len
        drop_a = (tar < theta_r) & (tar != 0.0)
        kept[drop_a] = 0.0
        tap = kept.sum(axis=0) / p_len
        drop_p = (tap < theta_p) & (tap != 0.0)
        kept[:, drop_p] = 0.0
        if not drop_a.any() and not drop_p.any():
            break

    tar = kept.sum(axis=1) / a_len
    tap = kept.sum(axis=0) / p_len
    return ItemScores(
        anomaly_detected=tar >= theta_r,
        anomaly_portion=np.minimum(tar, 1.0),
        prediction_length=p_len.astype(np.int64),
        prediction_correct=tap >= theta_p,
        prediction_portion=tap,
    )


def pool(items: list[ItemScores]) -> ETaPR:
    """eTaPR over several independent tracks (files or segments), as if scored as one stream with breaks."""
    a_score = np.concatenate([i.anomaly_score for i in items]) if items else np.array([])
    a_det = np.concatenate([i.anomaly_detected for i in items]) if items else np.array([], dtype=np.bool_)
    weight = np.concatenate([i.prediction_weight for i in items]) if items else np.array([])
    p_score = np.concatenate([i.prediction_score for i in items]) if items else np.array([])
    p_correct = (
        np.concatenate([i.prediction_correct for i in items]) if items else np.array([], dtype=np.bool_)
    )
    if a_score.size == 0 or weight.size == 0:
        return ETaPR(0.0, 0.0, 0.0, 0.0, 0.0, int(weight.size))
    recall = float(a_score.mean())
    precision = float((weight * p_score).sum() / weight.sum())
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return ETaPR(
        precision=precision,
        recall=recall,
        f1=f1,
        recall_detection=float(a_det.mean()),
        precision_detection=float(weight[p_correct].sum() / weight.sum()),
        false_predictions=int((~p_correct).sum()),
    )


def etapr(labels: BoolArray, alarms: BoolArray) -> ETaPR:
    """eTaPR of one stream of 0/1 labels and alarms."""
    return pool([item_scores(ranges(labels), ranges(alarms))])
