from __future__ import annotations

import numpy as np
import numpy.typing as npt
import pytest
from hypothesis import given
from hypothesis import strategies as st

from grid_model.metrics import SegmentResult, evaluate
from grid_model.scoring import SECONDS_PER_DAY

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.int64]


def result(
    n: int, attacks: list[tuple[int, int]], alarms: list[tuple[int, int]], hi: float = 2.0
) -> SegmentResult:
    """Scores are 0 except `hi` inside `alarms`; labels are 1 inside `attacks`."""
    scores = np.zeros(n)
    labels = np.zeros(n, dtype=np.int64)
    for a, b in alarms:
        scores[a:b] = hi
    for a, b in attacks:
        labels[a:b] = 1
    return SegmentResult(scores, labels)


def test_hand_worked_two_events_one_caught_one_missed_one_false_alarm() -> None:
    # 100 s. Attacks [10,20) and [50,60). Alarms: [13,16) inside attack 1, [80,82) on normal data.
    r = result(100, attacks=[(10, 20), (50, 60)], alarms=[(13, 16), (80, 82)])
    m = evaluate([r], threshold=1.0)

    assert m.events == 2
    assert m.events_detected == 1
    assert m.event_recall == 0.5
    assert m.false_alarm_events == 1
    assert m.normal_days == pytest.approx(80 / SECONDS_PER_DAY)
    assert m.false_alarms_per_day == pytest.approx(1 / (80 / SECONDS_PER_DAY))  # 1080 per day
    assert m.false_alarms_per_day == pytest.approx(1080.0)
    assert m.median_seconds_to_detect == 3.0  # alarm at 13, event starts at 10
    assert m.p90_seconds_to_detect == 3.0
    # points: tp = 3, fp = 2, fn = 20 - 3 = 17
    assert m.point_precision == pytest.approx(0.6)
    assert m.point_recall == pytest.approx(0.15)
    assert m.point_f1 == pytest.approx(0.24)
    # AUROC: 1600 pairs; wins 3*78 = 234; ties 3*2 + 17*78 = 1332 -> (234 + 666) / 1600
    assert m.auroc == pytest.approx(0.5625)
    # AUPRC: 0.15 * 0.6 + 0.85 * 0.2
    assert m.auprc == pytest.approx(0.26)


def test_to_json_roundtrips_every_field() -> None:
    m = evaluate([result(100, [(10, 20)], [(12, 14)])], 1.0)
    d = m.to_json()
    assert set(d) == {
        "events",
        "events_detected",
        "event_recall",
        "false_alarm_events",
        "normal_days",
        "false_alarms_per_day",
        "median_seconds_to_detect",
        "p90_seconds_to_detect",
        "point_precision",
        "point_recall",
        "point_f1",
        "auroc",
        "auprc",
    }


def test_two_detected_events_median_and_p90() -> None:
    # delays 2 and 6 -> median 4, p90 = 2 + 0.9 * 4 = 5.6
    r = result(100, attacks=[(10, 30), (50, 70)], alarms=[(12, 14), (56, 58)])
    m = evaluate([r], 1.0)
    assert m.events_detected == 2
    assert m.event_recall == 1.0
    assert m.median_seconds_to_detect == 4.0
    assert m.p90_seconds_to_detect == pytest.approx(5.6)
    assert m.false_alarm_events == 0
    assert m.false_alarms_per_day == 0.0


def test_alarm_starting_before_attack_and_overlapping_is_not_false_alarm() -> None:
    # Alarm [5,15) overlaps attack [10,20): detected with delay 0 (first alarm inside the event is at 10).
    m = evaluate([result(50, [(10, 20)], [(5, 15)])], 1.0)
    assert m.false_alarm_events == 0
    assert m.events_detected == 1
    assert m.median_seconds_to_detect == 0.0


def test_one_long_alarm_over_two_attacks_counts_once_but_detects_both() -> None:
    m = evaluate([result(100, [(10, 20), (30, 40)], [(10, 40)])], 1.0)
    assert m.events_detected == 2
    assert m.false_alarm_events == 0
    assert m.median_seconds_to_detect == 0.0


def test_two_separate_false_alarms() -> None:
    m = evaluate([result(100, [(50, 60)], [(5, 6), (20, 25)])], 1.0)
    assert m.false_alarm_events == 2
    assert m.events_detected == 0
    assert m.median_seconds_to_detect is None
    assert m.p90_seconds_to_detect is None
    assert m.point_recall == 0.0
    assert m.point_f1 == 0.0


def test_threshold_is_strict() -> None:
    m = evaluate([result(20, [(5, 10)], [(5, 10)], hi=1.0)], threshold=1.0)
    assert m.events_detected == 0  # a score equal to the threshold does not alarm
    assert m.point_precision == 0.0


def test_nan_warmup_never_alarms_and_is_excluded_from_auc() -> None:
    scores = np.array([np.nan, np.nan, 5.0, 5.0, 0.0, 0.0])
    labels = np.array([1, 1, 1, 1, 0, 0], dtype=np.int64)
    m = evaluate([SegmentResult(scores, labels)], 1.0)
    assert m.events == 1
    assert m.events_detected == 1
    assert m.median_seconds_to_detect == 2.0  # measured from the event start, warm-up included
    assert m.point_recall == 0.5  # the two warm-up attack seconds can never alarm
    assert m.auroc == 1.0  # NaN rows dropped; attacks (5, 5) beat normals (0, 0)
    assert m.auprc == 1.0
    assert m.false_alarm_events == 0


def test_no_attacks_gives_none_auc_and_zero_recall() -> None:
    m = evaluate([result(50, [], [(3, 4)])], 1.0)
    assert m.events == 0
    assert m.event_recall == 0.0
    assert m.auroc is None
    assert m.auprc is None
    assert m.false_alarm_events == 1


def test_all_attack_has_no_normal_time() -> None:
    m = evaluate([result(10, [(0, 10)], [(0, 10)])], 1.0)
    assert m.normal_days == 0.0
    assert m.false_alarms_per_day == 0.0
    assert m.auroc is None


def test_empty_results_and_single_row() -> None:
    m = evaluate([], 1.0)
    assert m.events == 0
    assert m.auroc is None
    single = evaluate([SegmentResult(np.array([3.0]), np.array([1], dtype=np.int64))], 1.0)
    assert single.events_detected == 1
    assert single.median_seconds_to_detect == 0.0


def test_segments_are_evaluated_independently_and_pooled() -> None:
    a = result(100, [(10, 20)], [(14, 16)])  # delay 4
    b = result(100, [(10, 20)], [(18, 19)], hi=3.0)  # delay 8
    c = result(100, [], [(50, 52)])  # one false alarm on pure normal data
    m = evaluate([a, b, c], 1.0)
    assert m.events == 2
    assert m.events_detected == 2
    assert m.median_seconds_to_detect == 6.0
    assert m.false_alarm_events == 1
    assert m.normal_days == pytest.approx((90 + 90 + 100) / SECONDS_PER_DAY)


def test_infinite_threshold_means_no_alarms() -> None:
    m = evaluate([result(60, [(10, 20)], [(10, 20)], hi=1e9)], float("inf"))
    assert m.events_detected == 0
    assert m.false_alarm_events == 0


@given(
    scores=st.lists(
        st.one_of(
            st.floats(min_value=-10, max_value=10, allow_nan=False),
            st.just(float("nan")),
        ),
        min_size=1,
        max_size=80,
    ),
    labels=st.lists(st.integers(min_value=0, max_value=1), min_size=80, max_size=80),
    threshold=st.floats(min_value=-10, max_value=10),
)
def test_metric_invariants(scores: list[float], labels: list[int], threshold: float) -> None:
    n = len(scores)
    m = evaluate([SegmentResult(np.array(scores), np.array(labels[:n], dtype=np.int64))], threshold)
    assert 0 <= m.events_detected <= m.events
    assert 0.0 <= m.event_recall <= 1.0
    assert 0.0 <= m.point_precision <= 1.0
    assert 0.0 <= m.point_recall <= 1.0
    assert 0.0 <= m.point_f1 <= 1.0
    assert m.false_alarm_events >= 0
    assert m.normal_days * SECONDS_PER_DAY == pytest.approx(labels[:n].count(0))
    if m.median_seconds_to_detect is not None:
        assert m.median_seconds_to_detect <= n
        assert m.p90_seconds_to_detect is not None
        assert m.p90_seconds_to_detect >= m.median_seconds_to_detect
    for auc in (m.auroc, m.auprc):
        assert auc is None or 0.0 <= auc <= 1.0
