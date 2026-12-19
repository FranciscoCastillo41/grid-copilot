"""One run: load splits, fit a detector, freeze the threshold on validation, then score the test splits once.

The test splits are read only after the threshold is frozen, and nothing computed from them flows back.
"""

from __future__ import annotations

import json
import logging
import platform
import subprocess
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path

import numpy as np
import polars as pl

from grid_model.config import RunConfig
from grid_model.data import Normaliser, Segment, Split, load_split, select, time_split, varying_tags
from grid_model.metrics import DetectionMetrics, SegmentResult, evaluate
from grid_model.models.base import Detector, FloatArray
from grid_model.models.cnn import CNNDetector
from grid_model.models.iforest import IForestDetector
from grid_model.models.pca import PCADetector
from grid_model.models.zscore import ZScoreDetector
from grid_model.scoring import causal_moving_average, count_events, threshold_for_false_alarm_rate

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class RunResult:
    run_id: str
    out_dir: Path
    threshold: float
    val_false_alarm_events: int
    metrics: DetectionMetrics


def build_detector(config: RunConfig, n_tags: int) -> Detector:
    m = config.model
    match m.kind:
        case "zscore":
            return ZScoreDetector(m)
        case "pca":
            return PCADetector(m, config.seed)
        case "iforest":
            return IForestDetector(m, config.seed)
        case "cnn":
            return CNNDetector(m, config.seed, n_tags)


def _git_sha() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return out.stdout.strip()


def _smoothed(detector: Detector, seg: Segment, norm: Normaliser, window: int) -> FloatArray:
    return causal_moving_average(detector.score(norm.transform(seg.values)), window)


def _load(config: RunConfig, names: list[str]) -> list[Split]:
    return [load_split(config.data.root, s, config.dataset_version) for s in names]


def _check_same_tags(splits: list[Split]) -> list[str]:
    tags = splits[0].tags
    for s in splits[1:]:
        if s.tags != tags:
            raise ValueError(f"split {s.name} has different tags from {splits[0].name}")
    return tags


def run(config: RunConfig, artifacts: Path) -> RunResult:
    np.random.seed(config.seed)  # noqa: NPY002 - belt and braces; all our own randomness uses explicit generators.
    run_id = f"{config.name}-{config.hash()}"
    out = artifacts / run_id
    out.mkdir(parents=True, exist_ok=True)

    # 1. Train data only: fit / validation by time, tag selection, normaliser.
    train = _load(config, config.data.train_splits)
    all_tags = _check_same_tags(train)
    if any(seg.labels is not None and seg.labels.any() for s in train for seg in s.segments):
        raise ValueError("train splits contain attack labels; they must be normal operation")
    fit_raw, val_raw = time_split([seg for s in train for seg in s.segments], config.data.val_fraction)
    tags = varying_tags(fit_raw, all_tags)
    fit = [select(s, all_tags, tags) for s in fit_raw]
    val = [select(s, all_tags, tags) for s in val_raw]
    norm = Normaliser.fit(fit, tags)

    detector = build_detector(config, len(tags))
    detector.fit([norm.transform(s.values) for s in fit], [norm.transform(s.values) for s in val])

    # 2. Freeze the threshold on validation.
    w = config.scoring.smooth_seconds
    val_scores = [_smoothed(detector, s, norm, w) for s in val]
    threshold = threshold_for_false_alarm_rate(val_scores, config.scoring.target_false_alarms_per_day)
    val_events = count_events(val_scores, threshold)
    log.info("threshold=%.6g val_false_alarm_events=%d", threshold, val_events)

    # 3. Only now read the test splits, score once, report.
    test = _load(config, config.data.test_splits)
    if _check_same_tags([train[0], *test]) != all_tags:
        raise ValueError("test tags differ from train tags")
    results: list[SegmentResult] = []
    frames: list[pl.DataFrame] = []
    for split in test:
        for seg_raw in split.segments:
            if seg_raw.labels is None:
                raise ValueError(f"test split {split.name} has no attack labels")
            seg = select(seg_raw, all_tags, tags)
            scores = _smoothed(detector, seg, norm, w)
            results.append(SegmentResult(scores, seg.labels if seg.labels is not None else seg_raw.labels))
            frames.append(
                pl.DataFrame(
                    {
                        "split": split.name,
                        "timestamp": seg.timestamps,
                        "score": scores,
                        "alarm": np.nan_to_num(scores, nan=-np.inf) > threshold,
                        "attack": seg_raw.labels,
                    }
                )
            )
    metrics = evaluate(results, threshold)

    # 4. Record everything needed to reproduce and audit the run.
    pl.concat(frames).write_parquet(out / "test_scores.parquet")
    (out / "config.resolved.json").write_text(config.model_dump_json(indent=2) + "\n")
    record = {
        "run_id": run_id,
        "git_sha": _git_sha(),
        "seed": config.seed,
        "dataset_version": config.dataset_version,
        "manifests": {s.name: s.manifest_sha256 for s in [*train, *test]},
        "fit_rows": sum(len(s) for s in fit),
        "val_rows": sum(len(s) for s in val),
        "tags_used": tags,
        "tags_dropped_constant": [t for t in all_tags if t not in tags],
        "normaliser": norm.to_json(),
        "threshold": {
            "value": threshold,
            "rule": "lowest threshold with <= target false-alarm events/day on validation (train tail)",
            "target_false_alarms_per_day": config.scoring.target_false_alarms_per_day,
            "val_false_alarm_events": val_events,
            "smooth_seconds": w,
        },
        "model": detector.describe(),
        "versions": {
            "python": platform.python_version(),
            **{p: version(p) for p in ("numpy", "polars", "scikit-learn", "torch")},
        },
    }
    (out / "run.json").write_text(json.dumps(record, indent=2) + "\n")
    (out / "metrics.json").write_text(json.dumps(metrics.to_json(), indent=2) + "\n")
    return RunResult(run_id, out, threshold, val_events, metrics)
