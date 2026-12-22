"""One run: load splits, fit a detector, freeze the threshold on validation, then score the test splits once.

The test splits are read only after the threshold is frozen, and nothing computed from them flows back.
"""

from __future__ import annotations

import json
import logging
import platform
import random
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import TypedDict

import numpy as np
import polars as pl

from grid_model.config import RunConfig
from grid_model.data import Normaliser, Segment, Split, load_split, select, time_split, varying_tags
from grid_model.metrics import DetectionMetrics, SegmentResult, evaluate
from grid_model.models.base import Detector, FloatArray
from grid_model.models.cnn import CNNDetector
from grid_model.models.drift import DriftDetector
from grid_model.models.graph import GraphDetector
from grid_model.models.iforest import IForestDetector
from grid_model.models.loop import LoopDetector
from grid_model.models.lstm_ae import LSTMAutoencoderDetector
from grid_model.models.pca import PCADetector
from grid_model.models.physics import PhysicsDetector
from grid_model.models.subsystem import SubsystemDetector
from grid_model.models.zscore import ZScoreDetector
from grid_model.scoring import causal_moving_average, count_events, threshold_for_false_alarm_rate

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class RunResult:
    run_id: str  # unique per execution: <config_id>-<start time>
    config_id: str  # <name>-<config hash>: identical for identical configs
    out_dir: Path
    threshold: float
    val_false_alarm_events: int
    metrics: DetectionMetrics


def build_detector(config: RunConfig, tags: list[str]) -> Detector:
    """`tags` are the varying tags, in the column order the detector will see."""
    m = config.model
    match m.kind:
        case "zscore":
            return ZScoreDetector(m)
        case "pca":
            return PCADetector(m, config.seed)
        case "iforest":
            return IForestDetector(m, config.seed)
        case "cnn":
            return CNNDetector(m, config.seed, len(tags))
        case "subsystem":
            return SubsystemDetector(m, config.seed, tags)
        case "physics":
            return PhysicsDetector(m, tags)
        case "drift":
            return DriftDetector(m, config.seed, tags)
        case "graph":
            return GraphDetector(m, config.seed, tags)
        case "lstm_ae":
            return LSTMAutoencoderDetector(m, config.seed, len(tags))
        case "loop":
            return LoopDetector(m, config.seed, tags)


class GitState(TypedDict):
    git_sha: str
    git_dirty: bool | None  # None: git could not be read


def git_state() -> GitState:
    """Commit and whether the working tree had uncommitted changes, so a result traces to exact code."""

    def git(*args: str) -> str | None:
        try:
            return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            return None

    status = git("status", "--porcelain", "--untracked-files=no")
    return {
        "git_sha": git("rev-parse", "HEAD") or "unknown",
        "git_dirty": None if status is None else status != "",
    }


def _load(config: RunConfig, names: list[str], *, labels: bool = True) -> list[Split]:
    return [load_split(config.data.root, s, config.dataset_version, labels=labels) for s in names]


def _check_same_tags(splits: list[Split]) -> list[str]:
    tags = splits[0].tags
    for s in splits[1:]:
        if s.tags != tags:
            raise ValueError(f"split {s.name} has different tags from {splits[0].name}")
    return tags


@dataclass(frozen=True)
class FittedPipeline:
    """A detector fitted on train data with its normaliser, tag list and frozen train-tail threshold.

    Built from train splits only; `score` takes any segment with the same tags and returns smoothed scores.
    """

    config: RunConfig
    train: list[Split]
    all_tags: list[str]
    tags: list[str]
    normaliser: Normaliser
    detector: Detector
    fit_rows: int
    val_segments: list[Segment]  # the attack-free train tail, tags already selected
    val_scores: list[FloatArray]  # smoothed scores on the train tail
    threshold: float
    val_false_alarm_events: int

    def check_tags(self, split: Split) -> None:
        if split.tags != self.all_tags:
            raise ValueError(f"split {split.name} has different tags from the train splits")

    def score(self, segment: Segment) -> FloatArray:
        """Smoothed score per row of one raw segment (all tags, in train order)."""
        seg = select(segment, self.all_tags, self.tags)
        raw = self.detector.score(self.normaliser.transform(seg.values))
        return causal_moving_average(raw, self.config.scoring.smooth_seconds)

    def record(self) -> dict[str, object]:
        """Provenance of the fit, for run records."""
        return {
            "config_hash": self.config.hash(),
            **git_state(),
            "seed": self.config.seed,
            "dataset_version": self.config.dataset_version,
            "train_manifests": {s.name: s.manifest_sha256 for s in self.train},
            "fit_rows": self.fit_rows,
            "val_rows": sum(len(s) for s in self.val_segments),
            "purge_seconds": self.config.data.purge_seconds,
            "tags_used": self.tags,
            "tags_dropped_constant": [t for t in self.all_tags if t not in self.tags],
            "normaliser": self.normaliser.to_json(),
            "threshold": {
                "value": self.threshold,
                "rule": "lowest threshold with <= target false-alarm events/day on validation (train tail)",
                "target_false_alarms_per_day": self.config.scoring.target_false_alarms_per_day,
                "val_false_alarm_events": self.val_false_alarm_events,
                "smooth_seconds": self.config.scoring.smooth_seconds,
            },
            "model": self.detector.describe(),
            "versions": {
                "python": platform.python_version(),
                **{p: version(p) for p in ("numpy", "polars", "scikit-learn", "torch")},
            },
        }


def fit_pipeline(config: RunConfig) -> FittedPipeline:
    """Read train splits only, split fit / train tail by time with a purge gap, fit, freeze the threshold."""
    random.seed(config.seed)
    np.random.seed(config.seed)  # noqa: NPY002 - belt and braces; all our own randomness uses explicit generators.
    train = _load(config, config.data.train_splits)
    all_tags = _check_same_tags(train)
    if any(seg.labels is not None and seg.labels.any() for s in train for seg in s.segments):
        raise ValueError("train splits contain attack labels; they must be normal operation")
    fit_raw, val_raw = time_split(
        [seg for s in train for seg in s.segments], config.data.val_fraction, config.data.purge_seconds
    )
    tags = varying_tags(fit_raw, all_tags)
    fit = [select(s, all_tags, tags) for s in fit_raw]
    val = [select(s, all_tags, tags) for s in val_raw]
    norm = Normaliser.fit(fit, tags)

    detector = build_detector(config, tags)
    detector.fit([norm.transform(s.values) for s in fit], [norm.transform(s.values) for s in val])

    w = config.scoring.smooth_seconds
    val_scores = [causal_moving_average(detector.score(norm.transform(s.values)), w) for s in val]
    threshold = threshold_for_false_alarm_rate(val_scores, config.scoring.target_false_alarms_per_day)
    val_events = count_events(val_scores, threshold)
    log.info("threshold=%.6g val_false_alarm_events=%d", threshold, val_events)
    return FittedPipeline(
        config=config,
        train=train,
        all_tags=all_tags,
        tags=tags,
        normaliser=norm,
        detector=detector,
        fit_rows=sum(len(s) for s in fit),
        val_segments=val,
        val_scores=val_scores,
        threshold=threshold,
        val_false_alarm_events=val_events,
    )


def run(config: RunConfig, artifacts: Path, started_at: datetime | None = None) -> RunResult:
    """`started_at` is injectable so tests need no wall clock; it only names and stamps the run."""
    started = started_at or datetime.now(UTC)
    config_id = f"{config.name}-{config.hash()}"
    run_id = f"{config_id}-{started.strftime('%Y%m%dT%H%M%S%fZ')}"
    out = artifacts / run_id
    out.mkdir(parents=True, exist_ok=False)  # never overwrite an earlier result

    # 1-2. Train data only: fit, then freeze the threshold on the train tail.
    pipeline = fit_pipeline(config)
    threshold = pipeline.threshold

    # 3. Only now read the test splits, score once, report.
    test = _load(config, config.data.test_splits)
    results: list[SegmentResult] = []
    frames: list[pl.DataFrame] = []
    for split in test:
        pipeline.check_tags(split)
        for seg_raw in split.segments:
            if seg_raw.labels is None:
                raise ValueError(f"test split {split.name} has no attack labels")
            scores = pipeline.score(seg_raw)
            results.append(SegmentResult(scores, seg_raw.labels))
            frames.append(
                pl.DataFrame(
                    {
                        "split": split.name,
                        "timestamp": seg_raw.timestamps,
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
        "config_id": config_id,
        "started_at": started.isoformat(),
        **pipeline.record(),
        "manifests": {s.name: s.manifest_sha256 for s in [*pipeline.train, *test]},
    }
    (out / "run.json").write_text(json.dumps(record, indent=2) + "\n")
    (out / "metrics.json").write_text(json.dumps(metrics.to_json(), indent=2) + "\n")
    if isinstance(pipeline.detector, CNNDetector):
        pipeline.detector.save(out / "weights.pt")  # gitignored; input to the ONNX export step
    return RunResult(run_id, config_id, out, threshold, pipeline.val_false_alarm_events, metrics)
