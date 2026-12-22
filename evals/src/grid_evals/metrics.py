"""Headline metrics of one alarm rule on a pile of labelled tracks, with 95% bootstrap CIs over events.

Bootstrap (ADR 0009 item 4): each track is cut into one block per attack event, at the midpoints of the
normal time between consecutive events. A block carries its event, its normal time and its alarms (an alarm
crossing a cut is split). Resampling blocks with replacement resamples events together with the normal time
around them, so false alarms/day and eTaPR precision get honest intervals too.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass

import numpy as np
from pydantic import BaseModel, ConfigDict
from sklearn.metrics import average_precision_score, roc_auc_score

from grid_evals.etapr import pool, ranges
from grid_evals.events import SECONDS_PER_DAY, BoolArray, FloatArray, Track, TrackEvents, track_events

BOOTSTRAP_RESAMPLES = 2000
BOOTSTRAP_SEED = 7
EVENT_TYPES = ("P1", "P2", "P3", "multi", "unknown")


class Interval(BaseModel):
    model_config = ConfigDict(frozen=True)
    value: float | None
    lo: float | None
    hi: float | None


class Summary(BaseModel):
    """One rule on one pile. Every headline number carries a 95% bootstrap interval."""

    model_config = ConfigDict(frozen=True)
    etapr_f1: Interval
    etapr_precision: Interval
    etapr_recall: Interval
    events: int
    events_caught: int
    event_recall: Interval
    false_alarms: int
    post_attack_false_alarms: int
    normal_days: float
    false_alarms_per_day: Interval
    # An alarm that never ends touches an attack, so it is no false alarm; this share shows it. Reports made
    # before this field have none.
    normal_time_in_alarm: float | None = None
    median_ttd_s: Interval
    p90_ttd_s: float | None
    point_precision: float
    point_recall: float
    point_f1: float
    recall_by_type: dict[str, tuple[int, int]]  # type -> (caught, events)
    auroc: float | None = None
    auprc: float | None = None


@dataclass(frozen=True)
class _Stats:
    """Per-block numbers, as arrays over blocks, from which any resample's metrics are sums."""

    a_score: FloatArray  # sum over the block's events (0 or 1 event)
    a_count: FloatArray
    a_caught: FloatArray
    p_wscore: FloatArray
    p_weight: FloatArray
    false_alarms: FloatArray
    normal_s: FloatArray
    delay: FloatArray  # -1 if not caught


def blocks(track: Track) -> list[tuple[int, int]]:
    """Half-open [start, stop) blocks, one per attack event, cut at the middle of the normal time between.

    An alarm crossing a cut is split, so in a resample it can count as two false alarms: the false-alarm CI is
    slightly wide (conservative). Cuts sit mid-way between attacks, where alarms are rare.
    """
    if track.labels is None:
        raise ValueError(f"{track.split}: blocks need labels")
    events = ranges(track.labels == 1)
    if events.shape[0] == 0:
        return [(0, len(track))]  # attack-free: one block with no event, so its normal time is resampled too
    cuts = [0]
    for (_, last), (nxt, _) in zip(events[:-1].tolist(), events[1:].tolist(), strict=True):
        cuts.append((last + 1 + nxt) // 2)
    cuts.append(len(track))
    return list(itertools.pairwise(cuts))


def _block_stats(tracks: list[Track], alarms: list[BoolArray]) -> _Stats:
    rows: list[tuple[float, ...]] = []
    for track, alarm in zip(tracks, alarms, strict=True):
        for a, b in blocks(track):
            ev = track_events(track.slice(a, b), alarm[a:b])
            w = ev.etapr.prediction_weight
            rows.append(
                (
                    float(ev.etapr.anomaly_score.sum()),
                    float(ev.caught.size),
                    float(ev.caught.sum()),
                    float((w * ev.etapr.prediction_score).sum()),
                    float(w.sum()),
                    float(ev.false_alarms),
                    float(ev.normal_seconds),
                    float(ev.delay_s[0]) if ev.delay_s.size else -1.0,
                )
            )
    m = np.array(rows, dtype=np.float64).reshape(-1, 8)
    return _Stats(*(m[:, i] for i in range(8)))


def _resampled(stats: _Stats, n: int, seed: int) -> dict[str, FloatArray]:
    """Metrics of `n` resamples of the blocks (one event each), as arrays of length n."""
    k = stats.a_score.shape[0]
    idx = np.random.default_rng(seed).integers(0, k, size=(n, k))
    count = stats.a_count[idx].sum(axis=1)
    recall = np.divide(stats.a_score[idx].sum(axis=1), count, out=np.zeros(n), where=count > 0)
    wsum = stats.p_weight[idx].sum(axis=1)
    precision = np.divide(stats.p_wscore[idx].sum(axis=1), wsum, out=np.zeros(n), where=wsum > 0)
    denom = precision + recall
    f1 = np.divide(2 * precision * recall, denom, out=np.zeros(n), where=denom > 0)
    normal = stats.normal_s[idx].sum(axis=1)
    fa = np.divide(
        stats.false_alarms[idx].sum(axis=1) * SECONDS_PER_DAY, normal, out=np.zeros(n), where=normal > 0
    )
    delays = np.where(stats.delay[idx] >= 0, stats.delay[idx], np.nan)
    caught_any = ~np.isnan(delays).all(axis=1)
    med = np.full(n, np.nan)
    med[caught_any] = np.nanmedian(delays[caught_any], axis=1)
    return {
        "f1": f1,
        "precision": precision,
        "recall": recall,
        "event_recall": np.divide(stats.a_caught[idx].sum(axis=1), count, out=np.zeros(n), where=count > 0),
        "fa_per_day": fa,
        "median_ttd": med,
    }


def _interval(value: float | None, samples: FloatArray) -> Interval:
    finite = samples[np.isfinite(samples)]
    if value is None or finite.size == 0:
        return Interval(value=value, lo=None, hi=None)
    lo, hi = np.percentile(finite, [2.5, 97.5])
    return Interval(value=value, lo=float(lo), hi=float(hi))


def summarise(
    tracks: list[Track],
    alarms: list[BoolArray],
    score: list[FloatArray] | None = None,
    resamples: int = BOOTSTRAP_RESAMPLES,
    seed: int = BOOTSTRAP_SEED,
) -> Summary:
    """Metrics of one alarm rule over labelled tracks. `score` (continuous, per second) adds AUROC/AUPRC."""
    evs: list[TrackEvents] = [track_events(t, a) for t, a in zip(tracks, alarms, strict=True)]
    e = pool([x.etapr for x in evs])
    caught = np.concatenate([x.caught for x in evs])
    delays = np.concatenate([x.delay_s for x in evs])
    types = [t for x in evs for t in x.types]
    normal_s = sum(x.normal_seconds for x in evs)
    false_alarms = sum(x.false_alarms for x in evs)
    tp = sum(x.alarm_seconds_on_attack for x in evs)
    fp = sum(x.alarm_seconds_on_normal for x in evs)
    attack_s = sum(x.attack_seconds for x in evs)
    point_p = tp / (tp + fp) if tp + fp else 0.0
    point_r = tp / attack_s if attack_s else 0.0
    point_f1 = 2 * point_p * point_r / (point_p + point_r) if point_p + point_r else 0.0
    caught_delays = delays[delays >= 0]
    fa_day = false_alarms / normal_s * SECONDS_PER_DAY if normal_s else 0.0
    by_type = {
        t: (int(sum(c for c, ty in zip(caught, types, strict=True) if ty == t)), types.count(t))
        for t in EVENT_TYPES
        if t in types
    }
    boot = _resampled(_block_stats(tracks, alarms), resamples, seed)

    auroc = auprc = None
    if score is not None:
        s = np.concatenate(score)
        y = np.concatenate([t.labels for t in tracks if t.labels is not None])
        ok = np.isfinite(s)
        if 0 < y[ok].sum() < ok.sum():
            auroc = float(np.asarray(roc_auc_score(y[ok], s[ok])))
            auprc = float(np.asarray(average_precision_score(y[ok], s[ok])))

    return Summary(
        etapr_f1=_interval(e.f1, boot["f1"]),
        etapr_precision=_interval(e.precision, boot["precision"]),
        etapr_recall=_interval(e.recall, boot["recall"]),
        events=int(caught.size),
        events_caught=int(caught.sum()),
        event_recall=_interval(float(caught.mean()) if caught.size else 0.0, boot["event_recall"]),
        false_alarms=false_alarms,
        post_attack_false_alarms=sum(x.post_attack_false_alarms for x in evs),
        normal_days=normal_s / SECONDS_PER_DAY,
        false_alarms_per_day=_interval(fa_day, boot["fa_per_day"]),
        normal_time_in_alarm=fp / normal_s if normal_s else None,
        median_ttd_s=_interval(
            float(np.median(caught_delays)) if caught_delays.size else None, boot["median_ttd"]
        ),
        p90_ttd_s=float(np.percentile(caught_delays, 90)) if caught_delays.size else None,
        point_precision=point_p,
        point_recall=point_r,
        point_f1=point_f1,
        recall_by_type=by_type,
        auroc=auroc,
        auprc=auprc,
    )


def ci_overlap(a: Interval, b: Interval) -> bool:
    if a.lo is None or a.hi is None or b.lo is None or b.hi is None:
        return True
    return a.lo <= b.hi and b.lo <= a.hi


class Paired(BaseModel):
    """`a - b` on the same bootstrap resamples (same event blocks for both rules), with 95% CIs."""

    model_config = ConfigDict(frozen=True)
    etapr_f1: Interval
    false_alarms_per_day: Interval
    events_caught: int  # a's caught minus b's caught, on the pile as is

    def verdict(self) -> str:
        """Plain words, only claiming what an interval that excludes zero supports."""
        f1, fa = self.etapr_f1, self.false_alarms_per_day
        parts: list[str] = []
        if f1.lo is not None and f1.lo > 0:
            parts.append("higher eTaPR F1")
        elif f1.hi is not None and f1.hi < 0:
            parts.append("lower eTaPR F1")
        if fa.hi is not None and fa.hi < 0:
            parts.append("fewer false alarms/day")
        elif fa.lo is not None and fa.lo > 0:
            parts.append("more false alarms/day")
        return ", ".join(parts) if parts else "no clear difference"


def paired(
    tracks: list[Track],
    alarms_a: list[BoolArray],
    alarms_b: list[BoolArray],
    resamples: int = BOOTSTRAP_RESAMPLES,
    seed: int = BOOTSTRAP_SEED,
) -> Paired:
    """Paired bootstrap (ADR 0009 item 4): blocks depend on the labels only, so one seed draws the same blocks
    for both rules and the difference is taken resample by resample."""
    sa, sb = _block_stats(tracks, alarms_a), _block_stats(tracks, alarms_b)
    ra, rb = _resampled(sa, resamples, seed), _resampled(sb, resamples, seed)
    ea = [track_events(t, a) for t, a in zip(tracks, alarms_a, strict=True)]
    eb = [track_events(t, b) for t, b in zip(tracks, alarms_b, strict=True)]
    f1 = pool([x.etapr for x in ea]).f1 - pool([x.etapr for x in eb]).f1
    normal = sum(x.normal_seconds for x in ea)
    fa_diff = sum(x.false_alarms for x in ea) - sum(x.false_alarms for x in eb)
    fa = fa_diff / normal * SECONDS_PER_DAY if normal else 0.0
    return Paired(
        etapr_f1=_interval(f1, ra["f1"] - rb["f1"]),
        false_alarms_per_day=_interval(fa, ra["fa_per_day"] - rb["fa_per_day"]),
        events_caught=int(sum(x.caught.sum() for x in ea) - sum(x.caught.sum() for x in eb)),
    )
