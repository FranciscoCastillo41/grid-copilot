"""Pick each rule's parameters on the labelled validation pile (ADR 0009 item 5).

Rule: maximise validation eTaPR F1 subject to <= `budget` false alarms/day on all attack-free validation time
(train tail + normal time of the validation files). Knife-edge guard: a candidate's F1 is the worst F1 over
its neighbours one grid step either side in every `k`, and the budget must hold at all of them. Ties go to
fewer false alarms, then to larger `k` (a higher, calmer line).
"""

from __future__ import annotations

import itertools
import logging
from dataclasses import dataclass

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from grid_evals.etapr import pool, ranges
from grid_evals.events import SECONDS_PER_DAY, FloatArray, Track, track_events
from grid_evals.fusion import (
    Anchors,
    And,
    Blend,
    Cascade,
    Layered,
    LayeredGated,
    Rule,
    Single,
    alarm,
    blend_anchor,
)

log = logging.getLogger(__name__)


class Grid(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    k_min: float = 0.5
    k_max: float = 4.0
    k_steps: int = Field(default=64, ge=3)
    windows: list[int] = Field(default_factory=lambda: [0, 30, 60, 120])
    blend_weights: list[float] = Field(default_factory=lambda: [round(0.1 * i, 1) for i in range(11)])
    votes: list[int] = Field(
        default_factory=lambda: [1, 2, 3], description="ADR 0013: layers that must agree"
    )
    false_alarm_budget_per_day: float = 1.0

    def ks(self) -> FloatArray:
        return np.geomspace(self.k_min, self.k_max, self.k_steps)


class Choice(BaseModel):
    """The chosen parameters of one candidate and what they scored on validation."""

    model_config = ConfigDict(frozen=True)
    name: str
    rule: Rule
    blend_line: float | None = None
    val_f1: float  # at the chosen point
    val_f1_guarded: float  # worst F1 over the neighbourhood
    val_false_alarms_per_day: float  # worst over the neighbourhood, attack-free validation time
    feasible: bool  # False if no grid point met the budget; then the calmest point is returned


@dataclass(frozen=True)
class Point:
    f1: float
    fa_day: float


def evaluate(
    rule: Rule, val: list[Track], tail: list[Track], anchors: Anchors, blend_line: float | None
) -> Point:
    evs = [track_events(t, alarm(rule, t, anchors, blend_line)) for t in val]
    fa = sum(e.false_alarms for e in evs) + sum(
        ranges(alarm(rule, t, anchors, blend_line)).shape[0] for t in tail
    )
    normal = sum(e.normal_seconds for e in evs) + sum(len(t) for t in tail)
    return Point(pool([e.etapr for e in evs]).f1, fa / normal * SECONDS_PER_DAY)


def _pick(
    name: str,
    shape: tuple[int, ...],
    make: dict[tuple[int, ...], Rule],
    points: dict[tuple[int, ...], Point],
    k_axes: tuple[int, ...],
    budget: float,
    blend_line: float | None = None,
) -> tuple[Choice, float]:
    """Best grid point by the guarded rule; also returns its guarded F1."""
    best: tuple[tuple[float, float, int], tuple[int, ...]] | None = None
    calmest: tuple[tuple[float, float, int], tuple[int, ...]] | None = None
    for idx in points:
        nbrs: list[tuple[int, ...]] = []
        for delta in itertools.product(*[(-1, 0, 1) if ax in k_axes else (0,) for ax in range(len(shape))]):
            j = tuple(i + d for i, d in zip(idx, delta, strict=True))
            if all(0 <= x < n for x, n in zip(j, shape, strict=True)):
                nbrs.append(j)
        f1 = min(points[j].f1 for j in nbrs)
        fa = max(points[j].fa_day for j in nbrs)
        k_rank = sum(idx[ax] for ax in k_axes)
        key = (f1, -fa, k_rank)
        if fa <= budget and (best is None or key > best[0]):
            best = (key, idx)
        calm_key = (-fa, f1, k_rank)
        if calmest is None or calm_key > calmest[0]:
            calmest = (calm_key, idx)
    assert calmest is not None
    feasible = best is not None
    key, idx = best if best is not None else ((calmest[0][1], calmest[0][0], calmest[0][2]), calmest[1])
    choice = Choice(
        name=name,
        rule=make[idx],
        blend_line=blend_line,
        val_f1=points[idx].f1,
        val_f1_guarded=key[0],
        val_false_alarms_per_day=-key[1],
        feasible=feasible,
    )
    return choice, key[0]


def calibrate_single(
    detector: str, val: list[Track], tail: list[Track], anchors: Anchors, grid: Grid
) -> Choice:
    ks = grid.ks()
    make: dict[tuple[int, ...], Rule] = {
        (i,): Single(detector=detector, k=float(k)) for i, k in enumerate(ks)
    }
    points = {i: evaluate(r, val, tail, anchors, None) for i, r in make.items()}
    return _pick(detector, (len(ks),), make, points, (0,), grid.false_alarm_budget_per_day)[0]


def calibrate_pair(kind: str, val: list[Track], tail: list[Track], anchors: Anchors, grid: Grid) -> Choice:
    """Cascade or AND: (k_tripwire, k_confirm) grid per window; the best window wins on the guarded key."""
    ks = grid.ks()
    best: Choice | None = None
    for w in grid.windows:
        make: dict[tuple[int, ...], Rule] = {}
        for i, j in itertools.product(range(len(ks)), range(len(ks))):
            cls = Cascade if kind == "cascade" else And
            make[(i, j)] = cls(k_tripwire=float(ks[i]), k_confirm=float(ks[j]), window=w)
        points = {idx: evaluate(r, val, tail, anchors, None) for idx, r in make.items()}
        choice, _ = _pick(kind, (len(ks), len(ks)), make, points, (0, 1), grid.false_alarm_budget_per_day)
        log.info("%s window=%d guarded_f1=%.4f", kind, w, choice.val_f1_guarded)
        if best is None or _better(choice, best):
            best = choice
    assert best is not None
    return best


def calibrate_blend(val: list[Track], tail: list[Track], anchors: Anchors, grid: Grid) -> Choice:
    ks = grid.ks()
    best: Choice | None = None
    for w in grid.blend_weights:
        line = blend_anchor(tail, w, anchors)
        make: dict[tuple[int, ...], Rule] = {(i,): Blend(w=w, k=float(k)) for i, k in enumerate(ks)}
        points = {i: evaluate(r, val, tail, anchors, line) for i, r in make.items()}
        choice, _ = _pick("blend", (len(ks),), make, points, (0,), grid.false_alarm_budget_per_day, line)
        if best is None or _better(choice, best):
            best = choice
    assert best is not None
    return best


def calibrate_layered(
    layers: list[str],
    val: list[Track],
    tail: list[Track],
    anchors: Anchors,
    grid: Grid,
    *,
    gated: bool = False,
    name: str = "layered",
) -> Choice:
    """ADR 0013 vote (ADR 0015 if `gated`): per (m, W), the guarded rule over the shared k; the best (m, W)
    wins on the same key."""
    ks = grid.ks()
    cls = LayeredGated if gated else Layered
    best: Choice | None = None
    for m in grid.votes:
        if m > len(layers):
            continue
        for w in grid.windows:
            make: dict[tuple[int, ...], Rule] = {
                (i,): cls(layers=list(layers), m=m, window=w, k=float(k)) for i, k in enumerate(ks)
            }
            points = {i: evaluate(r, val, tail, anchors, None) for i, r in make.items()}
            choice, _ = _pick(name, (len(ks),), make, points, (0,), grid.false_alarm_budget_per_day)
            log.info("%s m=%d window=%d guarded_f1=%.4f", name, m, w, choice.val_f1_guarded)
            if best is None or _better(choice, best):
                best = choice
    if best is None:
        raise ValueError(f"no vote size in {grid.votes} fits {len(layers)} layers")
    return best


def _better(a: Choice, b: Choice) -> bool:
    """Feasible beats infeasible; then guarded F1; then fewer false alarms."""
    return (a.feasible, a.val_f1_guarded, -a.val_false_alarms_per_day) > (
        b.feasible,
        b.val_f1_guarded,
        -b.val_false_alarms_per_day,
    )


def best_fusion(choices: list[Choice]) -> Choice:
    best = choices[0]
    for c in choices[1:]:
        if _better(c, best):
            best = c
    return best
