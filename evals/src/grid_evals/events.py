"""Scored tracks and the operator-facing event metrics: events caught, false alarms/day, time to detect.

A *track* is one contiguous 1 Hz run of one split (a file, or part of it between gaps). Alarms, events and
windows never cross a track edge.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import numpy.typing as npt

from grid_evals.etapr import ItemScores, item_scores, ranges

FloatArray = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]
IntArray = npt.NDArray[np.int64]

SECONDS_PER_DAY = 86_400
PROCESSES = ("P1", "P2", "P3")


@dataclass(frozen=True)
class Track:
    """Smoothed scores of every detector on one contiguous run. `labels` is None for unlabelled data."""

    split: str
    timestamps: IntArray
    scores: dict[str, FloatArray]
    labels: IntArray | None = None
    processes: dict[str, IntArray] = field(default_factory=lambda: {})  # e.g. {"P1": 0/1 per second}

    def __len__(self) -> int:
        return int(self.timestamps.shape[0])

    def with_labels(self, labels: IntArray, processes: dict[str, IntArray]) -> Track:
        if labels.shape != self.timestamps.shape:
            raise ValueError(f"{self.split}: {labels.shape[0]} labels for {len(self)} seconds")
        return Track(self.split, self.timestamps, self.scores, labels, processes)

    def slice(self, start: int, stop: int) -> Track:
        return Track(
            self.split,
            self.timestamps[start:stop],
            {k: v[start:stop] for k, v in self.scores.items()},
            None if self.labels is None else self.labels[start:stop],
            {k: v[start:stop] for k, v in self.processes.items()},
        )


def attack_mask(track: Track) -> BoolArray:
    return np.zeros(len(track), dtype=np.bool_) if track.labels is None else track.labels == 1


def event_type(track: Track, first: int, last: int) -> str:
    """P1, P2, P3, 'multi' (several processes), or 'unknown' (no process labels)."""
    hit = [p for p in PROCESSES if p in track.processes and track.processes[p][first : last + 1].any()]
    if not hit:
        return "unknown"
    return hit[0] if len(hit) == 1 else "multi"


@dataclass(frozen=True)
class TrackEvents:
    """Everything the metrics need from one track at one alarm mask. Additive across tracks."""

    etapr: ItemScores
    caught: BoolArray  # (n_events,) any alarm second inside the event
    delay_s: IntArray  # (n_events,) seconds from event start to first alarm; -1 if not caught
    types: list[str]
    false_alarms: int  # alarm events overlapping no attack
    post_attack_false_alarms: int  # of those, alarms starting within 300 s after an attack ended
    normal_seconds: int
    alarm_seconds_on_attack: int
    alarm_seconds_on_normal: int
    attack_seconds: int


POST_ATTACK_WINDOW_S = 300


def track_events(track: Track, alarm: BoolArray) -> TrackEvents:
    attack = attack_mask(track)
    events = ranges(attack)
    alarms = ranges(alarm)
    caught = np.zeros(events.shape[0], dtype=np.bool_)
    delay = np.full(events.shape[0], -1, dtype=np.int64)
    for i, (first, last) in enumerate(events.tolist()):
        hits = np.flatnonzero(alarm[first : last + 1])
        if hits.size:
            caught[i] = True
            delay[i] = int(hits[0])
    # Prefix sums answer "does alarm run [a, b] touch an attack second?" in O(1).
    csum = np.concatenate([[0], np.cumsum(attack)])
    touches = csum[alarms[:, 1] + 1] - csum[alarms[:, 0]] > 0 if alarms.size else np.array([], dtype=np.bool_)
    false_runs = alarms[~touches] if alarms.size else alarms
    post = 0
    if events.size and false_runs.size:
        ends = events[:, 1]
        idx = np.searchsorted(ends, false_runs[:, 0], side="right") - 1
        since = np.where(idx >= 0, false_runs[:, 0] - ends[np.maximum(idx, 0)], np.iinfo(np.int64).max)
        post = int(np.sum((idx >= 0) & (since <= POST_ATTACK_WINDOW_S)))
    return TrackEvents(
        etapr=item_scores(events, alarms),
        caught=caught,
        delay_s=delay,
        types=[event_type(track, int(a), int(b)) for a, b in events.tolist()],
        false_alarms=int(false_runs.shape[0]),
        post_attack_false_alarms=post,
        normal_seconds=int((~attack).sum()),
        alarm_seconds_on_attack=int((alarm & attack).sum()),
        alarm_seconds_on_normal=int((alarm & ~attack).sum()),
        attack_seconds=int(attack.sum()),
    )


def false_alarms_per_day(items: list[TrackEvents]) -> float:
    normal = sum(i.normal_seconds for i in items)
    return sum(i.false_alarms for i in items) / normal * SECONDS_PER_DAY if normal else 0.0
