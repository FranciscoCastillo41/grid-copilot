"""How fragile is an operating point? Three views of the CNN's Mac-vs-Linux drift.

1. `noise_sensitivity`: perturb a detector's smoothed scores by small multiplicative noise (on the train tail
   and on validation alike, as a different machine would), recompute the label-free anchor, and re-score the
   frozen rule. A knife-edge point moves false alarms/day and time to detect a lot for 1% noise.
2. `seed_study` (CLI `evals seeds`): retrain the CNN with other seeds. Different float kernels on another
   machine give different weights much as a different seed does; if Mac-vs-Linux differences sit inside the
   seed spread, the drift is ordinary training variance, not a platform bug.
3. `compare_scores` (CLI `evals compare-scores`): two `test_scores.parquet` of the same config from two
   machines; splits the metric difference into "scores differ" and "threshold differs".
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import polars as pl
from grid_model.scoring import threshold_for_false_alarm_rate
from pydantic import BaseModel, ConfigDict

from grid_evals.calibrate import Choice
from grid_evals.events import FloatArray, Track
from grid_evals.fusion import CONFIRM, Anchors, Blend, alarm, blend_anchor
from grid_evals.metrics import summarise

NOISE_LEVELS = (0.01, 0.02, 0.05)
NOISE_REPEATS = 5
NOISE_SEED = 11


class Sensitivity(BaseModel):
    model_config = ConfigDict(frozen=True)
    candidate: str
    noise: float  # relative std of the multiplicative noise on CNN scores
    anchor_change: list[float]  # relative change of the CNN anchor, per repeat
    events_caught: list[int]
    false_alarms_per_day: list[float]
    median_ttd_s: list[float | None]


def _perturb(tracks: list[Track], detector: str, noise: float, rng: np.random.Generator) -> list[Track]:
    out: list[Track] = []
    for t in tracks:
        s = t.scores[detector]
        noisy = s * (1.0 + noise * rng.standard_normal(s.shape[0]))
        out.append(Track(t.split, t.timestamps, {**t.scores, detector: noisy}, t.labels, t.processes))
    return out


def noise_sensitivity(
    choices: dict[str, Choice], val: list[Track], tail: list[Track], anchors: Anchors
) -> list[Sensitivity]:
    """CNN-score noise against every rule that uses the CNN."""
    out: list[Sensitivity] = []
    for name, choice in choices.items():
        uses_cnn = name in ("cnn", "cascade", "and", "blend")
        if not uses_cnn:
            continue
        for noise in NOISE_LEVELS:
            rng = np.random.default_rng(NOISE_SEED)
            change: list[float] = []
            caught: list[int] = []
            fa: list[float] = []
            ttd: list[float | None] = []
            for _ in range(NOISE_REPEATS):
                p_tail = _perturb(tail, CONFIRM, noise, rng)
                p_val = _perturb(val, CONFIRM, noise, rng)
                new_anchor = threshold_for_false_alarm_rate([t.scores[CONFIRM] for t in p_tail], 1.0)
                a = anchors.model_copy(update={"threshold": {**anchors.threshold, CONFIRM: new_anchor}})
                line = blend_anchor(p_tail, choice.rule.w, a) if isinstance(choice.rule, Blend) else None
                alarms = [alarm(choice.rule, t, a, line) for t in p_val]
                s = summarise(p_val, alarms, resamples=1000)
                change.append(new_anchor / anchors.threshold[CONFIRM] - 1.0)
                caught.append(s.events_caught)
                fa.append(s.false_alarms_per_day.value or 0.0)
                ttd.append(s.median_ttd_s.value)
            out.append(
                Sensitivity(
                    candidate=name,
                    noise=noise,
                    anchor_change=change,
                    events_caught=caught,
                    false_alarms_per_day=fa,
                    median_ttd_s=ttd,
                )
            )
    return out


class ScoreComparison(BaseModel):
    model_config = ConfigDict(frozen=True)
    seconds: int
    pearson: float
    rel_diff_p50: float
    rel_diff_p99: float
    threshold_a: float
    threshold_b: float
    alarm_agreement: float  # share of seconds where both runs alarm the same, each at its own threshold
    alarm_agreement_same_threshold: float  # both at run A's threshold: only the scores differ


def compare_scores(a: Path, b: Path, threshold_a: float, threshold_b: float) -> ScoreComparison:
    """Two Phase 2 `test_scores.parquet` files of the same config, e.g. one from the Mac, one from Linux."""
    fa = pl.read_parquet(a).select("split", "timestamp", "score")
    fb = pl.read_parquet(b).select("split", "timestamp", "score")
    j = (
        fa.join(fb, on=["split", "timestamp"], how="inner", suffix="_b")
        .drop_nulls()
        .filter(pl.col("score").is_not_nan() & pl.col("score_b").is_not_nan())
    )
    sa: FloatArray = j["score"].to_numpy()
    sb: FloatArray = j["score_b"].to_numpy()
    rel = np.abs(sa - sb) / np.maximum(np.abs(sa), 1e-12)
    return ScoreComparison(
        seconds=int(sa.size),
        pearson=float(np.corrcoef(sa, sb)[0, 1]),
        rel_diff_p50=float(np.percentile(rel, 50)),
        rel_diff_p99=float(np.percentile(rel, 99)),
        threshold_a=threshold_a,
        threshold_b=threshold_b,
        alarm_agreement=float(np.mean((sa > threshold_a) == (sb > threshold_b))),
        alarm_agreement_same_threshold=float(np.mean((sa > threshold_a) == (sb > threshold_a))),
    )
