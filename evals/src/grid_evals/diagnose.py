"""ADR 0012 item 8: what shifted between the frozen version and the new one. Reported, never used to choose.

Labels are read here only after every rule has been chosen; nothing in this module feeds back into a choice.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from grid_model.data import load_split, select
from grid_model.train import FittedPipeline
from sklearn.metrics import roc_auc_score

from grid_evals.etapr import ranges
from grid_evals.events import SECONDS_PER_DAY, FloatArray, Track, attack_mask, track_events
from grid_evals.fusion import Rule, Single, alarm
from grid_evals.pipeline import Fitted
from grid_evals.plan import resolve

PRE_EVENT_S = 300
TOP_SHIFTED = 10
DURATION_BUCKETS = ((0, 60, "< 1 min"), (60, 300, "1-5 min"), (300, 10**9, ">= 5 min"))


def process_of(tag: str) -> str:
    """P1..P4 from the HAI tag prefix; the x100* tags are the HIL simulator's setpoints and sums."""
    head = tag.split("_", 1)[0]
    return head if head in ("P1", "P2", "P3", "P4") else "HIL"


def tag_schema(reference_record: Path, pipeline: FittedPipeline) -> dict[str, Any]:
    ref = json.loads(reference_record.read_text())["detectors"]["pca"]
    old = set(ref["tags_used"]) | set(ref["tags_dropped_constant"])
    new = set(pipeline.all_tags)
    return {
        "reference_tags": len(old),
        "new_tags": len(new),
        "shared_tags": len(old & new),
        "added": sorted(new - old),
        "removed": sorted(old - new),
        "constant_in_new_train": sorted(set(pipeline.all_tags) - set(pipeline.tags)),
        "constant_in_reference_train": sorted(ref["tags_dropped_constant"]),
    }


def _standardised(
    pipeline: FittedPipeline, data_root: Path, dataset_version: str, split: str, tracks: list[Track]
) -> list[FloatArray]:
    """Train-fit z-scores of the detector's tags, one array per track, aligned with the scored tracks."""
    segments = load_split(resolve(data_root), split, dataset_version, labels=False).segments
    if len(segments) != len(tracks):
        raise ValueError(f"{split}: {len(segments)} segments for {len(tracks)} scored tracks")
    out: list[FloatArray] = []
    for seg, t in zip(segments, tracks, strict=True):
        if not np.array_equal(seg.timestamps, t.timestamps):
            raise ValueError(f"{split}: segment and scored track disagree on timestamps")
        out.append(pipeline.normaliser.transform(select(seg, pipeline.all_tags, pipeline.tags).values))
    return out


def anchor_drift(fitted: Fitted, labelled: dict[str, list[Track]]) -> dict[str, dict[str, float]]:
    """False alarms/day at k = 1 (each detector's own train-tail line): 1.0 or below on the train tail by
    construction; on the test files' normal time it shows whether the line still holds there."""
    out: dict[str, dict[str, float]] = {}
    for d in fitted.pipelines:
        rule = Single(detector=d, k=1.0)
        tail_alarms = sum(ranges(alarm(rule, t, fitted.anchors)).shape[0] for t in fitted.tail)
        row = {"train_tail": tail_alarms / sum(len(t) for t in fitted.tail) * SECONDS_PER_DAY}
        for f, tracks in labelled.items():
            evs = [track_events(t, alarm(rule, t, fitted.anchors)) for t in tracks]
            normal = sum(e.normal_seconds for e in evs)
            row[f] = sum(e.false_alarms for e in evs) / normal * SECONDS_PER_DAY if normal else 0.0
        out[d] = row
    return out


def auroc_by_file(fitted: Fitted, labelled: dict[str, list[Track]]) -> dict[str, dict[str, float | None]]:
    out: dict[str, dict[str, float | None]] = {}
    for d in fitted.pipelines:
        out[d] = {}
        for f, tracks in labelled.items():
            s = np.concatenate([t.scores[d] for t in tracks])
            y = np.concatenate([attack_mask(t) for t in tracks])
            ok = np.isfinite(s)
            both = 0 < y[ok].sum() < ok.sum()
            out[d][f] = float(np.asarray(roc_auc_score(y[ok], s[ok]))) if both else None
    return out


def diagnose(
    fitted: Fitted,
    labelled: dict[str, list[Track]],
    headline: dict[str, Rule],
    data_root: Path,
    dataset_version: str,
    reference_record: Path,
) -> dict[str, Any]:
    """`headline`: evaluation file -> the headline rule chosen on the *other* file (cross-fitted)."""
    pipeline = fitted.pipelines.get("pca") or next(iter(fitted.pipelines.values()))
    tags = pipeline.tags
    tail_z = np.concatenate([pipeline.normaliser.transform(s.values) for s in pipeline.val_segments])
    tail_mean = tail_z.mean(axis=0)

    normal_sum = np.zeros(len(tags))
    normal_n = 0
    events: list[dict[str, Any]] = []
    for f, tracks in labelled.items():
        zs = _standardised(pipeline, data_root, dataset_version, f, tracks)
        for t, z in zip(tracks, zs, strict=True):
            attack = attack_mask(t)
            normal_sum += z[~attack].sum(axis=0)
            normal_n += int((~attack).sum())
            mask = alarm(headline[f], t, fitted.anchors)
            prev_end = -1
            for first, last in ranges(attack).tolist():
                # Baseline: up to 300 s before the attack, never reaching into the previous one.
                pre = z[max(0, first - PRE_EVENT_S, prev_end + 1) : first]
                prev_end = last
                base = pre.mean(axis=0) if pre.shape[0] else tail_mean
                dev = np.abs(z[first : last + 1].mean(axis=0) - base)
                top = tags[int(np.argmax(dev))]
                hits = np.flatnonzero(mask[first : last + 1])
                events.append(
                    {
                        "file": f,
                        "start": datetime.fromtimestamp(int(t.timestamps[first]) / 1000, UTC).isoformat(),
                        "duration_s": last - first + 1,
                        "caught": bool(hits.size),
                        "delay_s": int(hits[0]) if hits.size else None,
                        "top_tag": top,
                        "top_tag_shift_sd": float(dev.max()),
                        "process": process_of(top),
                    }
                )
    shift = normal_sum / max(normal_n, 1) - tail_mean
    order = np.argsort(-np.abs(shift))[:TOP_SHIFTED]

    by_process: dict[str, list[int]] = {}
    by_duration: dict[str, list[int]] = {}
    for e in events:
        for table, key in (
            (by_process, e["process"]),
            (by_duration, next(n for lo, hi, n in DURATION_BUCKETS if lo <= e["duration_s"] < hi)),
        ):
            row = table.setdefault(key, [0, 0])
            row[0] += int(e["caught"])
            row[1] += 1
    return {
        "tags": tag_schema(reference_record, pipeline),
        "anchor_fa_per_day": anchor_drift(fitted, labelled),
        "auroc": auroc_by_file(fitted, labelled),
        "tag_shift_detector": pipeline.config.name,
        "tag_shift": [{"tag": tags[i], "shift_sd": float(shift[i])} for i in order.tolist()],
        "events": events,
        "caught_by_inferred_process": by_process,
        "caught_by_duration": by_duration,
    }
