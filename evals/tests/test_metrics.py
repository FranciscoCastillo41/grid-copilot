from __future__ import annotations

import numpy as np
import pytest

from grid_evals.events import Track
from grid_evals.metrics import Interval, blocks, ci_overlap, summarise


def _track(labels: list[int], processes: dict[str, list[int]] | None = None) -> Track:
    n = len(labels)
    return Track(
        "t",
        np.arange(n, dtype=np.int64) * 1000,
        {},
        np.array(labels, dtype=np.int64),
        {k: np.array(v, dtype=np.int64) for k, v in (processes or {}).items()},
    )


def test_blocks_cut_midway_between_events() -> None:
    #           0  1  2  3  4  5  6  7  8  9 10 11
    labels = [0, 1, 1, 0, 0, 0, 0, 0, 1, 0, 0, 0]
    # Event 1 ends at 2, event 2 starts at 8: cut at (3 + 8) // 2 = 5.
    assert blocks(_track(labels)) == [(0, 5), (5, 12)]
    assert blocks(_track([0, 0, 0])) == [(0, 3)]


def test_summary_hand_worked() -> None:
    labels = [0] * 10 + [1] * 10 + [0] * 20 + [1] * 10 + [0] * 10
    alarm = np.zeros(60, dtype=bool)
    alarm[13:20] = True  # catches event 1 after 3 s, fully inside
    alarm[55:57] = True  # false alarm
    s = summarise([_track(labels, {"P1": labels, "P2": [0] * 60})], [alarm], resamples=1000)
    assert (s.events, s.events_caught) == (2, 1)
    assert s.false_alarms == 1
    assert s.normal_days == pytest.approx(40 / 86_400)
    assert s.false_alarms_per_day.value == pytest.approx(86_400 / 40)
    assert s.median_ttd_s.value == 3.0
    assert s.recall_by_type == {"P1": (1, 2)}
    assert s.point_precision == pytest.approx(7 / 9)
    assert s.point_recall == pytest.approx(7 / 20)
    # eTaPR: anomaly 1 portion 0.7 -> 0.85, anomaly 2 -> 0; recall 0.425.
    # Predictions: [13,19] fully inside (w sqrt 7, score 1), [55,56] outside (w sqrt 2, 0).
    w1, w2 = np.sqrt(7), np.sqrt(2)
    assert s.etapr_recall.value == pytest.approx(0.425)
    assert s.etapr_precision.value == pytest.approx(w1 / (w1 + w2))
    f1 = s.etapr_f1
    assert f1.lo is not None
    assert f1.hi is not None
    assert f1.value is not None
    assert f1.lo <= f1.value <= f1.hi


def test_bootstrap_is_seeded() -> None:
    labels = [0, 1, 1, 0, 0, 0, 1, 0, 0, 1, 1, 1, 0]
    alarm = np.array(labels, dtype=bool)
    alarm[11] = False
    a = summarise([_track(labels)], [alarm], resamples=1000, seed=3)
    b = summarise([_track(labels)], [alarm], resamples=1000, seed=3)
    assert a == b


def test_ci_overlap() -> None:
    assert ci_overlap(Interval(value=1, lo=0, hi=2), Interval(value=3, lo=2, hi=4))
    assert not ci_overlap(Interval(value=1, lo=0, hi=1.5), Interval(value=3, lo=2, hi=4))


def test_attack_free_tracks_are_resampled_too() -> None:
    """A track with no event still carries normal time and false alarms into every bootstrap interval."""
    labels = [0, 0, 1, 1, 1, 0, 0, 0]
    alarm = np.array(labels, dtype=bool)
    quiet = _track([0] * 20)
    quiet_alarm = np.zeros(20, dtype=bool)
    quiet_alarm[5:7] = True
    s = summarise([_track(labels), quiet], [alarm, quiet_alarm], resamples=1000)
    fa = s.false_alarms_per_day
    assert fa.value == pytest.approx(86_400 / 25)
    assert fa.lo is not None
    assert fa.hi is not None
    assert fa.value is not None
    assert fa.lo == 0.0
    assert fa.hi > fa.value
