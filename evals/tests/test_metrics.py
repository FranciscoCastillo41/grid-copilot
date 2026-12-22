from __future__ import annotations

import numpy as np
import pytest

from grid_evals.events import Track
from grid_evals.metrics import Interval, blocks, ci_overlap, paired, summarise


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
    assert s.normal_time_in_alarm == pytest.approx(2 / 40)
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
    assert ci_overlap(Interval(value=3, lo=2, hi=4), Interval(value=1, lo=0, hi=2))
    assert not ci_overlap(Interval(value=1, lo=0, hi=1.5), Interval(value=3, lo=2, hi=4))


def test_an_alarm_that_never_ends_has_no_false_alarms_and_all_normal_time() -> None:
    s = summarise([_track([0] * 20 + [1] * 5 + [0] * 20)], [np.ones(45, dtype=bool)], resamples=1000)
    assert (s.events_caught, s.false_alarms) == (1, 0)
    assert s.normal_time_in_alarm == 1.0


def test_no_normal_time_gives_no_rates() -> None:
    s = summarise([_track([1] * 5)], [np.ones(5, dtype=bool)], resamples=1000)
    assert (s.false_alarms_per_day.value, s.normal_time_in_alarm, s.auroc) == (0.0, None, None)


def _delayed(delays: list[int | None], length: int = 101) -> tuple[Track, np.ndarray]:
    """One attack per entry, first alarmed after that many seconds; None is a missed attack."""
    labels: list[int] = []
    alarm: list[bool] = []
    for delay in delays:
        labels += [0] * 20 + [1] * length
        alarm += [False] * 20 + [i == delay for i in range(length)]
    return _track([*labels, *[0] * 20]), np.array([*alarm, *[False] * 20])


@pytest.mark.parametrize(
    ("delays", "median", "p90"),
    [
        ([0, 10], (5.0, 0.0, 10.0), 9.0),
        ([0, 0], (0.0, 0.0, 0.0), 0.0),  # an alarm on the first second counts
        ([*[0] * 20, 100], (0.0, 0.0, 0.0), 0.0),  # one late catch does not move a median
    ],
)
def test_time_to_detect(delays: list[int | None], median: tuple[float, float, float], p90: float) -> None:
    track, alarm = _delayed(delays)
    s = summarise([track], [alarm], resamples=1000)
    assert (s.median_ttd_s.value, s.median_ttd_s.lo, s.median_ttd_s.hi) == median
    assert s.p90_ttd_s == pytest.approx(p90)


def test_each_resample_draws_as_many_blocks_as_there_are() -> None:
    track, alarm = _delayed([0, None] * 50, length=5)
    recall = summarise([track], [alarm]).event_recall
    # 100 attacks, half caught: the interval of a binomial share is 0.5 +/- 1.96 * 0.05.
    assert recall.value == 0.5
    assert recall.lo == pytest.approx(0.40, abs=0.02)
    assert recall.hi == pytest.approx(0.60, abs=0.02)


def test_auroc_ranks_attacks_above_normal_and_skips_warm_up() -> None:
    labels = [0, 0, 1, 1]
    score = np.array([np.nan, 0.1, 0.8, 0.9])
    s = summarise([_track(labels)], [np.array(labels, dtype=bool)], [score], resamples=1000)
    assert (s.auroc, s.auprc) == (1.0, 1.0)


def test_paired_difference_is_the_first_rule_minus_the_second() -> None:
    labels = ([0] * 30 + [1] * 10) * 12 + [0] * 30
    calm = np.array(labels, dtype=bool)
    noisy = calm.copy()
    noisy[5::40] = True  # one false alarm in each of the 13 normal stretches of 30 s
    p = paired([_track(labels)], [calm], [noisy], resamples=1000)
    assert p.false_alarms_per_day.value == pytest.approx(-13 / 390 * 86_400)
    assert p.false_alarms_per_day.hi is not None
    assert p.false_alarms_per_day.hi < 0
    assert "fewer false alarms/day" in p.verdict()
    assert "more false alarms/day" in paired([_track(labels)], [noisy], [calm], resamples=1000).verdict()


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
