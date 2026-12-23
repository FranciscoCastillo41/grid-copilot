from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from reference_etapr import evaluate as reference

from grid_evals.etapr import etapr, item_scores, pool, ranges

GOLDEN = Path(__file__).parent / "golden" / "etapr_reference.json"


def _run(
    labels: list[int], alarms: list[int], theta_p: float = 0.5, theta_r: float = 0.1, delta: float = 0.0
):
    lab = np.array(labels, dtype=bool)
    ala = np.array(alarms, dtype=bool)
    return pool([item_scores(ranges(lab), ranges(ala), theta_p, theta_r, delta)])


def test_ranges_hand_cases() -> None:
    assert ranges(np.array([], dtype=bool)).tolist() == []
    assert ranges(np.array([1, 1, 0, 0, 1, 0, 1], dtype=bool)).tolist() == [[0, 1], [4, 4], [6, 6]]


def test_perfect_alarm_scores_one() -> None:
    r = etapr(np.array([0, 0, 1, 1, 1, 0], dtype=bool), np.array([0, 0, 1, 1, 1, 0], dtype=bool))
    assert (r.precision, r.recall, r.f1, r.false_predictions) == (1.0, 1.0, 1.0, 0)


def test_hand_worked_partial_hit() -> None:
    # Anomaly [5, 14] (10 s). Alarm [12, 19] (8 s): 3 s inside, 5 s after.
    # Recall: covered 3/10 >= 0.1 -> detected, portion 0.3 -> eTaR = (1 + 0.3) / 2 = 0.65.
    # Precision: inside 3/8 = 0.375 < theta_p 0.5 -> pruned to 0 -> eTaP = 0.
    # Pruning then removes the prediction's credit from the anomaly too: eTaR = 0.
    r = _run([0] * 5 + [1] * 10 + [0] * 5, [0] * 12 + [1] * 8)
    assert r.recall == 0.0
    assert r.precision == 0.0
    assert r.false_predictions == 1


def test_hand_worked_two_predictions() -> None:
    # Anomaly [10, 29] (20 s). Alarms [12, 15] (4 s, all inside) and [40, 48] (9 s, outside).
    # Anomaly: 4/20 = 0.2 >= 0.1 -> eTaR = (1 + 0.2) / 2 = 0.6.
    # Predictions: first 1.0 inside -> score 1, weight 2; second 0 -> score 0, weight 3. eTaP = 2/5 = 0.4.
    labels = [0] * 10 + [1] * 20 + [0] * 20
    alarms = [0] * 12 + [1] * 4 + [0] * 24 + [1] * 9 + [0]
    r = _run(labels, alarms)
    assert r.recall == pytest.approx(0.6)
    assert r.precision == pytest.approx(0.4)
    assert r.f1 == pytest.approx(2 * 0.6 * 0.4 / 1.0)
    assert r.false_predictions == 1
    assert r.recall_detection == 1.0
    assert r.precision_detection == pytest.approx(0.4)


def test_covering_exactly_a_tenth_of_an_attack_detects_it() -> None:
    # 1 s of 10 s is theta_r itself: detected, portion 0.1 -> eTaR = (1 + 0.1) / 2.
    r = etapr(np.array([0] + [1] * 10 + [0], dtype=bool), np.array([0, 1] + [0] * 10, dtype=bool))
    assert (r.recall, r.precision) == (pytest.approx(0.55), 1.0)


def test_no_alarms_or_no_attacks_score_zero() -> None:
    assert etapr(np.array([0, 1, 1, 0], dtype=bool), np.zeros(4, dtype=bool)).f1 == 0.0
    r = etapr(np.zeros(4, dtype=bool), np.array([0, 1, 1, 0], dtype=bool))
    assert r.f1 == 0.0
    assert r.false_predictions == 1


def test_pooling_tracks_equals_one_stream_with_a_break() -> None:
    a = ([0, 1, 1, 1, 0, 0], [0, 0, 1, 1, 1, 0])
    b = ([1, 1, 0, 0, 0, 1, 1, 1, 1], [0, 1, 1, 1, 0, 0, 0, 1, 0])
    pooled = pool(
        [item_scores(ranges(np.array(x, dtype=bool)), ranges(np.array(y, dtype=bool))) for x, y in (a, b)]
    )
    joined = _run([*a[0], 0, *b[0]], [*a[1], 0, *b[1]])
    assert pooled == joined


streams = st.integers(min_value=10, max_value=200).flatmap(
    lambda n: st.tuples(
        st.lists(st.integers(0, 1), min_size=n, max_size=n),
        st.lists(st.integers(0, 1), min_size=n, max_size=n),
    )
)


@settings(max_examples=300, deadline=None)
@given(
    data=streams,
    params=st.sampled_from([(0.5, 0.1, 0.0), (0.5, 0.1, 0.3), (0.7, 0.3, 0.0), (0.3, 0.05, 1.0)]),
)
def test_matches_reference_port(
    data: tuple[list[int], list[int]], params: tuple[float, float, float]
) -> None:
    labels, alarms = data
    ref = reference(labels, alarms, *params)
    got = _run(labels, alarms, *params)
    assert got.precision == pytest.approx(ref["eTaP"], abs=1e-9)
    assert got.recall == pytest.approx(ref["eTaR"], abs=1e-9)
    assert got.f1 == pytest.approx(ref["f1"], abs=1e-9)
    assert got.recall_detection == pytest.approx(ref["eTaRd"], abs=1e-9)
    assert got.precision_detection == pytest.approx(ref["eTaPd"], abs=1e-9)
    assert got.false_predictions == ref["n_false"]


@pytest.mark.skipif(
    not GOLDEN.exists(),
    reason="the real eTaPR code has not been run; only its port is checked (see golden/make_etapr_golden.py)",
)
def test_matches_reference_implementation_outputs() -> None:
    cases = json.loads(GOLDEN.read_text())["cases"]
    for c in cases:
        got = _run(c["labels"], c["alarms"], c["theta_p"], c["theta_r"], c["delta"])
        assert got.precision == pytest.approx(c["eTaP"], abs=1e-9)
        assert got.recall == pytest.approx(c["eTaR"], abs=1e-9)
        assert got.f1 == pytest.approx(c["f1"], abs=1e-9)
        assert got.false_predictions == c["n_false"]
