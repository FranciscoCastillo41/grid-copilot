"""ADR 0016: the physics-informed graph detector's validation run on HAI 21.03, and its localisation check.

Same flow as ADR 0013 (`run_against_reference`): the graph detector's line is chosen on validation by the ADR
0009 rule, frozen, and only then compared once on held-out 21.03 (third look) with the PCA champion, copied
verbatim. Localisation is reported beside it and never selected on: for each caught event, is the process the
detector points to at its first alarm second one of the event's labelled processes?
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

import numpy as np
from grid_model.data import load_split, select
from grid_model.models.graph import GraphDetector
from grid_model.scoring import causal_moving_average
from pydantic import BaseModel, Field

from grid_evals import calibrate as cal
from grid_evals.etapr import ranges
from grid_evals.events import PROCESSES, BoolArray, IntArray, Track
from grid_evals.fusion import TRIPWIRE, alarm
from grid_evals.layered import ReferencePlan, run_against_reference
from grid_evals.pipeline import Fitted
from grid_evals.plan import resolve

log = logging.getLogger(__name__)


class GraphPlan(ReferencePlan):
    candidate: str = Field(description="The graph detector's name in `detectors`")


class Localisation(BaseModel):
    caught_events: int
    correct: int  # the named process is one of the event's labelled processes
    chance_process: str | None  # the process most often among caught events' labels
    chance_correct: int  # hits of always naming `chance_process`


def localise_event(track: Track, top: IntArray, first: int, last: int, mask: BoolArray) -> bool | None:
    """None if the event was missed; else whether `top` (process index per second) at its first alarm second
    names a labelled process of the event."""
    hits = np.flatnonzero(mask[first : last + 1])
    if not hits.size:
        return None
    t = first + int(hits[0])
    named = int(top[t])
    if named >= len(PROCESSES) or PROCESSES[named] not in track.processes:
        return False
    return bool(track.processes[PROCESSES[named]][first : last + 1].any())


def localisation(tracks: list[Track], alarms: list[BoolArray], tops: list[IntArray]) -> Localisation:
    caught: list[tuple[bool, set[str]]] = []
    for track, mask, top in zip(tracks, alarms, tops, strict=True):
        if track.labels is None:
            raise ValueError(f"{track.split}: localisation needs labels")
        for first, last in ranges(track.labels == 1).tolist():
            ok = localise_event(track, top, first, last, mask)
            if ok is not None:
                labelled = {p for p, v in track.processes.items() if v[first : last + 1].any()}
                caught.append((ok, labelled))
    counts = {p: sum(p in labelled for _, labelled in caught) for p in PROCESSES}
    chance = max(PROCESSES, key=lambda p: counts[p]) if caught else None
    return Localisation(
        caught_events=len(caught),
        correct=sum(ok for ok, _ in caught),
        chance_process=chance,
        chance_correct=counts[chance] if chance else 0,
    )


def process_tops(
    fitted: Fitted, name: str, data_root: Path, version: str, tracks: list[Track]
) -> list[IntArray]:
    """Per track, the index (in `PROCESSES` order; P4/other map past its end) of the process with the highest
    smoothed score each second. Reads the splits' sensor values again, never their labels."""
    p = fitted.pipelines[name]
    detector = p.detector
    if not isinstance(detector, GraphDetector):
        raise TypeError(f"{name} is not a graph detector")
    order = detector.graph.processes()
    column = [PROCESSES.index(g) if g in PROCESSES else len(PROCESSES) + i for i, g in enumerate(order)]
    segments = {
        (s.name, int(seg.timestamps[0])): seg
        for split in sorted({t.split for t in tracks})
        for s in [load_split(resolve(data_root), split, version, labels=False)]
        for seg in s.segments
    }
    out: list[IntArray] = []
    for t in tracks:
        seg = select(segments[(t.split, int(t.timestamps[0]))], p.all_tags, p.tags)
        raw = detector.process_scores(p.normaliser.transform(seg.values))
        smooth = np.column_stack(
            [causal_moving_average(raw[:, j], p.config.scoring.smooth_seconds) for j in range(raw.shape[1])]
        )
        best = np.argmax(np.nan_to_num(smooth, nan=-np.inf), axis=1)
        out.append(np.asarray(column, dtype=np.int64)[best])
    return out


def run_graph_validation(plan: GraphPlan, out_root: Path, started: datetime | None = None) -> Path:
    missing = [d for d in (TRIPWIRE, plan.candidate) if d not in plan.detectors]
    if missing:
        raise ValueError(f"{missing} have no detector config")

    def choose(val: list[Track], fitted: Fitted) -> tuple[dict[str, cal.Choice], str]:
        c = cal.calibrate_single(plan.candidate, val, fitted.tail, fitted.anchors, plan.grid)
        log.info("chose %s", c.rule)
        return {plan.candidate: c}, plan.candidate

    def extra(
        fitted: Fitted, choices: dict[str, cal.Choice], val: list[Track], held: list[Track]
    ) -> dict[str, object]:
        rule = choices[plan.candidate].rule
        out: dict[str, object] = {}
        for pile, tracks in (("validation", val), (plan.heldout_label, held)):
            tops = process_tops(fitted, plan.candidate, plan.data_root, plan.dataset_version, tracks)
            alarms = [alarm(rule, t, fitted.anchors) for t in tracks]
            out[pile] = localisation(tracks, alarms, tops).model_dump()
        return {"localisation": {plan.candidate: out}}

    return run_against_reference(plan, out_root, choose, "validation (graph)", extra, started)
