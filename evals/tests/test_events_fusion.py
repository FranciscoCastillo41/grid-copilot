from __future__ import annotations

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from grid_evals.events import Track, track_events
from grid_evals.fusion import (
    Anchors,
    And,
    Blend,
    Cascade,
    Single,
    alarm,
    blend_score,
    cascade,
    compute_anchors,
    held,
)


def _track(labels: list[int], **scores: list[float]) -> Track:
    n = len(labels)
    return Track(
        "t",
        np.arange(n, dtype=np.int64) * 1000,
        {k: np.array(v, dtype=np.float64) for k, v in scores.items()},
        np.array(labels, dtype=np.int64),
    )


def _b(xs: list[int]) -> np.ndarray:
    return np.array(xs, dtype=bool)


def test_track_events_hand_worked() -> None:
    # Attacks at [2, 4] and [10, 11]. Alarms at [3, 5] (catches #1 after 1 s), [7, 7] (false, 3 s after
    # attack #1 ended: post-attack), [14, 15] (false). Attack #2 missed.
    labels = [0, 0, 1, 1, 1, 0, 0, 0, 0, 0, 1, 1, 0, 0, 0, 0]
    alarms = _b([0, 0, 0, 1, 1, 1, 0, 1, 0, 0, 0, 0, 0, 0, 1, 1])
    ev = track_events(_track(labels), alarms)
    assert ev.caught.tolist() == [True, False]
    assert ev.delay_s.tolist() == [1, -1]
    assert ev.false_alarms == 2
    assert ev.post_attack_false_alarms == 2  # both start within 300 s of an attack end
    assert ev.normal_seconds == 11
    assert (ev.alarm_seconds_on_attack, ev.alarm_seconds_on_normal) == (2, 4)


@pytest.mark.parametrize(
    ("alarms", "caught", "delays"),
    [
        ([0, 1, 1, 0, 0, 0, 0], [True, False], [0, -1]),  # starts before the attack, ends on its first second
        ([0, 0, 1, 1, 1, 1, 0], [True, True], [0, 0]),  # one alarm over both attacks
    ],
)
def test_an_alarm_that_touches_an_attack_is_not_false(
    alarms: list[int], caught: list[bool], delays: list[int]
) -> None:
    ev = track_events(_track([0, 0, 1, 1, 0, 1, 0]), _b(alarms))
    assert ev.false_alarms == 0
    assert ev.caught.tolist() == caught
    assert ev.delay_s.tolist() == delays


@pytest.mark.parametrize(("start", "counted"), [(309, 1), (310, 0)])
def test_post_attack_alarms_start_within_300_s_of_the_last_attack_second(start: int, counted: int) -> None:
    labels = [0] * 5 + [1] * 5 + [0] * 600  # last attack second: 9
    alarms = np.zeros(len(labels), dtype=bool)
    alarms[start] = True
    ev = track_events(_track(labels), alarms)
    assert (ev.false_alarms, ev.post_attack_false_alarms) == (1, counted)


def test_an_attack_on_two_processes_is_multi() -> None:
    labels = np.array([0, 1, 1, 0], dtype=np.int64)
    both = _track([0] * 4).with_labels(labels, {"P1": labels, "P2": np.array([0, 0, 1, 0], dtype=np.int64)})
    assert track_events(both, _b([0] * 4)).types == ["multi"]


def test_a_score_on_the_line_does_not_alarm() -> None:
    anchors = Anchors(threshold={"pca": 1.0}, log_mean={}, log_std={})
    assert alarm(Single(detector="pca", k=1.5), _track([0, 0], pca=[1.5, 1.6]), anchors).tolist() == [
        False,
        True,
    ]


def test_anchors_hold_the_mean_and_spread_of_the_log_scores() -> None:
    a = compute_anchors([_track([0, 0], pca=[1.0, float(np.exp(4))])], {"pca": 1.0})
    assert (a.log_mean["pca"], a.log_std["pca"]) == (pytest.approx(2.0), pytest.approx(2.0))


def test_blend_hand_case() -> None:
    e = float(np.e)
    track = _track([0, 0], pca=[e**2, e**3], cnn=[e**4, e**4])
    anchors = Anchors(threshold={}, log_mean={"pca": 0.0, "cnn": 0.0}, log_std={"pca": 1.0, "cnn": 2.0})
    # z(PCA) = 2, 3 and z(CNN) = 4 / 2 = 2: 0.25 * z(PCA) + 0.75 * z(CNN) = 2.0, 2.25.
    np.testing.assert_allclose(blend_score(track, 0.25, anchors), [2.0, 2.25])
    # The line is the anchor plus ln k: 1.1 + 1 = 2.1.
    assert alarm(Blend(w=0.25, k=e), track, anchors, blend_line=1.1).tolist() == [False, True]


def test_held_hand_case() -> None:
    assert held(_b([0, 1, 0, 0, 0, 1]), 2).tolist() == [False, True, True, True, False, True]
    assert held(_b([0, 1, 0]), 0).tolist() == [False, True, False]


def test_cascade_hand_cases() -> None:
    trip = _b([0, 1, 1, 1, 1, 0, 0, 1, 1, 0])
    # Confirm fires at 3: first PCA alarm is shown from 3 to 4; second PCA alarm never confirmed.
    assert cascade(trip, _b([0, 0, 0, 1, 0, 0, 0, 0, 0, 0]), 0).tolist() == [
        False,
        False,
        False,
        True,
        True,
        False,
        False,
        False,
        False,
        False,
    ]
    # Confirm fired 2 s before the second PCA alarm: with window 2 it is shown at once, with 1 it is not.
    confirm = _b([0, 0, 0, 0, 0, 1, 0, 0, 0, 0])
    assert cascade(trip, confirm, 2)[7:9].tolist() == [True, True]
    assert not cascade(trip, confirm, 1)[7:9].any()


@settings(max_examples=200, deadline=None)
@given(
    n=st.integers(5, 60),
    data=st.data(),
    window=st.integers(0, 8),
)
def test_rules_are_causal(n: int, data: st.DataObject, window: int) -> None:
    """Changing the future never changes past alarms."""
    p = np.array(data.draw(st.lists(st.floats(0, 3), min_size=n, max_size=n)))
    c = np.array(data.draw(st.lists(st.floats(0, 3), min_size=n, max_size=n)))
    cut = data.draw(st.integers(1, n))
    p2, c2 = p.copy(), c.copy()
    p2[cut:] = 3 - p2[cut:]
    c2[cut:] = 3 - c2[cut:]
    anchors = Anchors(threshold={"pca": 1.0, "cnn": 1.0}, log_mean={}, log_std={})
    for rule in (
        Cascade(k_tripwire=1.2, k_confirm=1.5, window=window),
        And(k_tripwire=1.2, k_confirm=1.5, window=window),
        Single(detector="cnn", k=1.5),
    ):
        a = alarm(rule, _track([0] * n, pca=list(p), cnn=list(c)), anchors)
        b = alarm(rule, _track([0] * n, pca=list(p2), cnn=list(c2)), anchors)
        assert a[:cut].tolist() == b[:cut].tolist()


def test_nan_scores_never_alarm() -> None:
    anchors = Anchors(threshold={"cnn": 1.0}, log_mean={}, log_std={})
    t = _track([0, 0, 0], cnn=[float("nan"), 5.0, float("nan")])
    assert alarm(Single(detector="cnn", k=1.0), t, anchors).tolist() == [False, True, False]


def test_track_requires_matching_labels() -> None:
    t = _track([0, 0], cnn=[1.0, 1.0])
    with pytest.raises(ValueError, match="labels"):
        t.with_labels(np.zeros(3, dtype=np.int64), {})
