"""A line-by-line, loop-based port of the reference eTaPR (saurf4ng/eTaPR@af9e7ae, `etapr.py` + `tapr.py`),
kept deliberately close to the original's structure so it can be checked against it by eye. Used only as a
test oracle for the vectorised `grid_evals.etapr`. The real reference has not been run here;
`tests/golden/make_etapr_golden.py` would write its outputs for `test_etapr.py` to compare.
"""

# Ported from eTaPR, whose licence is:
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

import numpy as np


def _stream_to_ranges(stream: list[int]) -> list[tuple[int, int]]:
    # File_IO.load_stream_2_range(stream, normal=0, anomaly=1)
    out: list[tuple[int, int]] = []
    start, end, prev = -1, -1, -2
    for i, val in enumerate(stream):
        if val == 1 and prev in (0, -2):
            start = i
        elif val == 0 and prev == 1:
            end = i - 1
            out.append((start, end))
        prev = val
    if start > end:
        out.append((start, len(stream) - 1))
    return out


def _sum_uniform(start: int, end: int) -> float:
    return float(max(0, end - start + 1))


def _sum_decay(start: int, end: int, org_start: int, org_end: int) -> float:
    val = 0.0
    for t in range(start, end + 1):
        x = -6.0 if org_start == org_end else -6.0 + (t - org_start) * 12.0 / (org_end - org_start)
        val += 1 / (1 + math.exp(x))
    return val


def evaluate(
    labels: list[int], alarms: list[int], theta_p: float, theta_r: float, delta: float
) -> dict[str, float]:
    anomalies = _stream_to_ranges(labels)
    predictions = _stream_to_ranges(alarms)
    ambiguous: list[tuple[int, int]] = []
    for i, (a0, a1) in enumerate(anomalies):
        s = a1 + 1
        e = s + int(delta * (a1 - a0))
        if i + 1 < len(anomalies) and e > anomalies[i + 1][0]:
            e = anomalies[i + 1][0] - 1
        if s > e:
            s, e = -2, -1
        ambiguous.append((s, e))

    def score(a: tuple[int, int], amb: tuple[int, int], p: tuple[int, int]) -> float:
        total = _sum_uniform(max(a[0], p[0]), min(a[1], p[1]))
        if amb[0] < amb[1]:
            total += _sum_decay(max(amb[0], p[0]), min(amb[1], p[1]), amb[0], amb[1])
        return total

    n_a, n_p = len(anomalies), len(predictions)
    weights = [math.sqrt(p1 - p0 + 1) for p0, p1 in predictions]
    mat = np.zeros((n_a, n_p))
    for i in range(n_a):
        for j in range(n_p):
            mat[i, j] = score(anomalies[i], ambiguous[i], predictions[j])
    max_a = np.array([float(a1 - a0 + 1) for a0, a1 in anomalies])
    max_p = np.array([float(p1 - p0 + 1) for p0, p1 in predictions])
    elm = mat.copy()
    while n_a and n_p:
        tars = elm.sum(axis=1) / max_a
        drop_a = set(np.where(tars < theta_r)[0]) - set(np.where(tars == 0.0)[0])
        for i in drop_a:
            elm[i] = 0.0
        taps = elm.sum(axis=0) / max_p
        drop_p = set(np.where(taps < theta_p)[0]) - set(np.where(taps == 0.0)[0])
        for j in drop_p:
            elm[:, j] = 0.0
        if not drop_a and not drop_p:
            break
    if n_a == 0 or n_p == 0:
        return {"eTaP": 0.0, "eTaR": 0.0, "eTaPd": 0.0, "eTaRd": 0.0, "f1": 0.0, "n_false": float(n_p)}

    tar = elm.sum(axis=1) / max_a
    d_r = np.where(tar >= theta_r, 1.0, 0.0)
    p_r = np.minimum(tar, 1.0)
    etar = float(((d_r + d_r * p_r) / 2).mean())
    tap = elm.sum(axis=0) / max_p
    d_p = np.where(tap >= theta_p, 1.0, 0.0)
    etap = sum(weights[j] * (d_p[j] + d_p[j] * tap[j]) / 2 for j in range(n_p)) / sum(weights)
    etapd = sum(weights[j] for j in range(n_p) if d_p[j]) / sum(weights)
    f1 = 0.0 if etar + etap == 0 else 2 * etar * etap / (etar + etap)
    return {
        "eTaP": float(etap),
        "eTaR": etar,
        "eTaPd": float(etapd),
        "eTaRd": float(d_r.mean()),
        "f1": float(f1),
        "n_false": float(n_p - int(d_p.sum())),
    }
