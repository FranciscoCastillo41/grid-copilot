"""Provisional detection metrics, so Phase 2 can compare detectors before Phase 3 exists.

Phase 3 (`evals/`) owns the headline numbers: eTaPR against the reference implementation, bootstrap CIs.
These are simpler, hand-checkable measures that answer the operator's two questions:
how many attacks did it catch, and how often did it cry wolf.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import numpy.typing as npt
from sklearn.metrics import average_precision_score, roc_auc_score

from grid_model.scoring import SECONDS_PER_DAY, runs

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.int64]


@dataclass(frozen=True)
class SegmentResult:
    """Smoothed scores and labels for one contiguous labelled segment."""

    scores: FloatArray
    labels: IntArray


@dataclass(frozen=True)
class DetectionMetrics:
    events: int
    events_detected: int
    event_recall: float
    false_alarm_events: int
    normal_days: float
    false_alarms_per_day: float
    median_seconds_to_detect: float | None
    p90_seconds_to_detect: float | None
    point_precision: float
    point_recall: float
    point_f1: float
    auroc: float | None
    auprc: float | None

    def to_json(self) -> dict[str, float | int | None]:
        return asdict(self)


def _as_float(value: object) -> float:
    # sklearn's stubs type these scores as float | tuple; for binary labels they are a single float.
    return float(np.asarray(value))


def evaluate(results: list[SegmentResult], threshold: float) -> DetectionMetrics:
    """Event and point metrics at a frozen threshold.

    - An attack event is a maximal run of label 1. It is detected if any second inside it alarms;
      time to detect is seconds from the event start to its first alarm.
    - A false alarm is an alarm event (maximal run above threshold) that overlaps no attack event.
    - Normal days = labelled-normal seconds / 86 400.
    - Seconds with no score (NaN, warm-up) count as "no alarm" and are excluded from AUROC/AUPRC.
    """
    n_events = detected = false_alarms = normal_seconds = 0
    tp = fp = fn = 0
    delays: list[int] = []
    all_scores: list[FloatArray] = []
    all_labels: list[IntArray] = []
    for r in results:
        alarm = np.nan_to_num(r.scores, nan=-np.inf) > threshold
        attack = r.labels == 1
        for start, stop in runs(attack):
            n_events += 1
            hits = np.flatnonzero(alarm[start:stop])
            if hits.size:
                detected += 1
                delays.append(int(hits[0]))
        false_alarms += sum(1 for a, b in runs(alarm) if not attack[a:b].any())
        normal_seconds += int(np.sum(~attack))
        tp += int(np.sum(alarm & attack))
        fp += int(np.sum(alarm & ~attack))
        fn += int(np.sum(~alarm & attack))
        scored = ~np.isnan(r.scores)
        all_scores.append(r.scores[scored])
        all_labels.append(r.labels[scored])

    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    scores = np.concatenate(all_scores) if all_scores else np.array([])
    labels = np.concatenate(all_labels) if all_labels else np.array([], dtype=np.int64)
    both_classes = labels.size > 0 and 0 < labels.sum() < labels.size
    normal_days = normal_seconds / SECONDS_PER_DAY
    return DetectionMetrics(
        events=n_events,
        events_detected=detected,
        event_recall=detected / n_events if n_events else 0.0,
        false_alarm_events=false_alarms,
        normal_days=normal_days,
        false_alarms_per_day=false_alarms / normal_days if normal_days else 0.0,
        median_seconds_to_detect=float(np.median(delays)) if delays else None,
        p90_seconds_to_detect=float(np.percentile(delays, 90)) if delays else None,
        point_precision=precision,
        point_recall=recall,
        point_f1=f1,
        auroc=_as_float(roc_auc_score(labels, scores)) if both_classes else None,
        auprc=_as_float(average_precision_score(labels, scores)) if both_classes else None,
    )
