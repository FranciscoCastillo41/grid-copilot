from __future__ import annotations

import itertools

import numpy as np
import numpy.typing as npt
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from grid_model.scoring import (
    SECONDS_PER_DAY,
    causal_moving_average,
    count_events,
    runs,
    threshold_for_false_alarm_rate,
)

FloatArray = npt.NDArray[np.float64]

finite = st.floats(min_value=-1e3, max_value=1e3, allow_nan=False, allow_infinity=False)
maybe_nan = st.one_of(finite, st.just(float("nan")))


def arr(xs: list[float]) -> FloatArray:
    return np.array(xs, dtype=np.float64)


# --- causal_moving_average -------------------------------------------------------------------------------


def test_moving_average_hand_example() -> None:
    out = causal_moving_average(arr([1, 2, 3, 4, 5]), 3)
    np.testing.assert_allclose(out, [1.0, 1.5, 2.0, 3.0, 4.0])


def test_moving_average_window_one_is_identity() -> None:
    x = arr([3, -1, 4, 1, 5])
    np.testing.assert_array_equal(causal_moving_average(x, 1), x)


def test_moving_average_window_longer_than_input() -> None:
    np.testing.assert_allclose(causal_moving_average(arr([2, 4, 6]), 100), [2.0, 3.0, 4.0])


def test_moving_average_empty_and_single() -> None:
    assert causal_moving_average(arr([]), 3).shape == (0,)
    np.testing.assert_array_equal(causal_moving_average(arr([7.0]), 5), [7.0])


def test_moving_average_nan_stays_nan_and_is_excluded() -> None:
    out = causal_moving_average(arr([1, np.nan, 3, 4]), 2)
    assert out[0] == 1.0
    assert np.isnan(out[1])
    assert out[2] == 3.0  # window [nan, 3] -> mean of the one valid value
    assert out[3] == 3.5


def test_moving_average_leading_nan_warmup() -> None:
    out = causal_moving_average(arr([np.nan, np.nan, 2.0, 4.0]), 3)
    assert np.isnan(out[:2]).all()
    np.testing.assert_allclose(out[2:], [2.0, 3.0])


def test_moving_average_all_nan() -> None:
    assert np.isnan(causal_moving_average(arr([np.nan] * 4), 2)).all()


@pytest.mark.parametrize("window", [0, -3])
def test_moving_average_rejects_bad_window(window: int) -> None:
    with pytest.raises(ValueError, match="window"):
        causal_moving_average(arr([1.0]), window)


@given(
    xs=st.lists(maybe_nan, min_size=1, max_size=60),
    tail=st.lists(maybe_nan, min_size=60, max_size=60),
    i=st.integers(min_value=0, max_value=59),
    window=st.integers(min_value=1, max_value=20),
)
def test_moving_average_has_no_future_leakage(
    xs: list[float], tail: list[float], i: int, window: int
) -> None:
    i = i % len(xs)
    base = arr(xs)
    changed = base.copy()
    changed[i + 1 :] = arr(tail)[: len(xs) - i - 1]
    a = causal_moving_average(base, window)
    b = causal_moving_average(changed, window)
    np.testing.assert_array_equal(a[: i + 1], b[: i + 1])  # bit-identical, NaN positions included


@given(xs=st.lists(maybe_nan, min_size=1, max_size=60), window=st.integers(min_value=1, max_value=20))
def test_moving_average_matches_naive(xs: list[float], window: int) -> None:
    x = arr(xs)
    out = causal_moving_average(x, window)
    for i in range(len(xs)):
        chunk = x[max(0, i + 1 - window) : i + 1]
        valid = chunk[~np.isnan(chunk)]
        if np.isnan(x[i]) or valid.size == 0:
            assert np.isnan(out[i])
        else:
            assert out[i] == pytest.approx(valid.mean(), abs=1e-9)


@given(xs=st.lists(finite, min_size=1, max_size=60), window=st.integers(min_value=1, max_value=20))
def test_moving_average_bounded_by_window_extremes(xs: list[float], window: int) -> None:
    x = arr(xs)
    out = causal_moving_average(x, window)
    for i in range(len(xs)):
        chunk = x[max(0, i + 1 - window) : i + 1]
        assert chunk.min() - 1e-9 <= out[i] <= chunk.max() + 1e-9


# --- runs ------------------------------------------------------------------------------------------------


def test_runs_hand_cases() -> None:
    def mask(xs: list[int]) -> npt.NDArray[np.bool_]:
        return np.array(xs, dtype=np.bool_)

    assert runs(mask([])) == []
    assert runs(mask([0, 0, 0])) == []
    assert runs(mask([1, 1, 1])) == [(0, 3)]
    assert runs(mask([1])) == [(0, 1)]
    assert runs(mask([1, 0, 1])) == [(0, 1), (2, 3)]
    assert runs(mask([0, 1, 1, 0, 0, 1])) == [(1, 3), (5, 6)]
    assert runs(mask([1, 1, 0])) == [(0, 2)]
    assert runs(mask([0, 1, 1])) == [(1, 3)]


@given(bits=st.lists(st.booleans(), max_size=100))
def test_runs_reconstruct_mask(bits: list[bool]) -> None:
    mask = np.array(bits, dtype=np.bool_)
    found = runs(mask)
    rebuilt = np.zeros(len(bits), dtype=np.bool_)
    for a, b in found:
        assert b > a
        rebuilt[a:b] = True
    np.testing.assert_array_equal(rebuilt, mask)
    for (_, stop), (start, _) in itertools.pairwise(found):
        assert start > stop  # maximal: runs are never adjacent


# --- count_events ----------------------------------------------------------------------------------------


def test_count_events_strictly_above_and_nan_never_alarms() -> None:
    s = arr([1, 2, 2, 1, np.nan, 3])
    assert count_events([s], 1.0) == 2  # [2,2] and [3]; NaN splits nothing and alarms nothing
    assert count_events([s], 2.0) == 1  # only 3: equal is not above
    assert count_events([s], 3.0) == 0


def test_count_events_segments_are_independent() -> None:
    assert count_events([arr([5, 5]), arr([5, 5])], 1.0) == 2  # one event per segment, never merged


# --- threshold_for_false_alarm_rate ----------------------------------------------------------------------


def target_for_budget(budget: int, n_samples: int) -> float:
    """Per-day target with floor(target * days) == budget; the half-event margin avoids float edges."""
    return (budget + 0.5) * SECONDS_PER_DAY / n_samples


def test_threshold_hand_example() -> None:
    s = arr([1, 5, 1, 3, 1, 4, 1, 2, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1])
    # events above t: t=1 -> 4, t=2 -> 3, t=3 -> 2, t=4 -> 1, t=5 -> 0
    assert threshold_for_false_alarm_rate([s], target_for_budget(1, 20)) == 4.0
    assert threshold_for_false_alarm_rate([s], target_for_budget(2, 20)) == 3.0
    assert threshold_for_false_alarm_rate([s], target_for_budget(3, 20)) == 2.0
    assert threshold_for_false_alarm_rate([s], target_for_budget(4, 20)) == 1.0
    assert threshold_for_false_alarm_rate([s], target_for_budget(0, 20)) == 5.0


def test_threshold_non_monotone_event_count_takes_stable_threshold() -> None:
    # t=1: one merged event (passes); t=1.5: two events (fails); t=5: none. Budget 1.
    # 1.0 passes but sits below a failing candidate, so the stable rule returns 5.0.
    s = arr([1, 5, 1.5, 5, 1, 1, 1, 1])
    assert count_events([s], 1.0) == 1
    assert count_events([s], 1.5) == 2
    assert threshold_for_false_alarm_rate([s], target_for_budget(1, 8)) == 5.0


def test_threshold_regression_passing_island_below_failing_block() -> None:
    """Review finding: low isolated spikes pass, a dense alternating block above them fails.

    The old coarse/fine search returned a value inside the high block; the rule must return the lowest
    candidate above which every candidate passes, and it must not depend on how many distinct values exist.
    """
    spikes: list[float] = []
    for v in (0.1, 0.2, 0.3):
        spikes += [0.0, v, 0.0]
    block = np.empty(4000)
    block[0::2] = 10.0 + np.arange(2000) * 5e-3  # 10..20
    block[1::2] = 100.0 + np.arange(2000) * 5e-2  # 100..200
    s = arr([*spikes, 0.0, *block.tolist(), 0.0])
    got = threshold_for_false_alarm_rate([s], target_for_budget(1, s.size))
    assert got == brute_force([s], 1)
    assert count_events([s], got) <= 1


def test_threshold_zero_budget_returns_max() -> None:
    s = arr([0.1, 0.9, 0.3])
    t = threshold_for_false_alarm_rate([s], 1e-3)
    assert t == 0.9
    assert count_events([s], t) == 0


def test_threshold_ignores_nan_and_counts_days_from_scored_seconds() -> None:
    s = arr([np.nan, np.nan, 1, 5, 1, 4, 1, 1])  # 6 scored seconds
    t = threshold_for_false_alarm_rate([s], target_for_budget(1, 6))
    assert t == 4.0


def test_threshold_pools_segments() -> None:
    a, b = arr([1, 5, 1, 1]), arr([1, 4, 1, 1])
    # 8 scored seconds, budget 1: need to silence one of the two single-sample events.
    assert threshold_for_false_alarm_rate([a, b], target_for_budget(1, 8)) == 4.0


def test_threshold_all_nan_raises() -> None:
    with pytest.raises(ValueError, match="finite"):
        threshold_for_false_alarm_rate([arr([np.nan, np.nan])], 1.0)


def test_threshold_empty_raises() -> None:
    with pytest.raises(ValueError, match="finite"):
        threshold_for_false_alarm_rate([arr([])], 1.0)


def test_threshold_single_sample() -> None:
    assert threshold_for_false_alarm_rate([arr([2.5])], 1.0) == 2.5


def brute_force(val_scores: list[FloatArray], budget: int) -> float:
    """Reference for the stable rule: lowest candidate such that it and every higher candidate pass."""
    candidates = np.unique(np.concatenate([s[~np.isnan(s)] for s in val_scores]))
    answer = float(candidates[-1])
    for c in candidates[::-1]:
        if count_events(val_scores, float(c)) > budget:
            break
        answer = float(c)
    return answer


small_scores = st.lists(
    st.one_of(st.integers(min_value=0, max_value=12).map(float), st.just(float("nan"))),
    min_size=1,
    max_size=40,
)


@given(segments=st.lists(small_scores, min_size=1, max_size=3), budget=st.integers(min_value=0, max_value=6))
def test_threshold_matches_brute_force_and_respects_budget(segments: list[list[float]], budget: int) -> None:
    val = [arr(s) for s in segments]
    n_scored = sum(int(np.sum(~np.isnan(s))) for s in val)
    if n_scored == 0:
        return
    result = threshold_for_false_alarm_rate(val, target_for_budget(budget, n_scored))
    assert count_events(val, result) <= budget
    assert result == brute_force(val, budget)


@settings(max_examples=30, deadline=None)
@given(seed=st.integers(min_value=0, max_value=2**32 - 1), budget=st.integers(min_value=0, max_value=40))
def test_threshold_matches_brute_force_with_many_distinct_values(seed: int, budget: int) -> None:
    """Hundreds of distinct values, NaN gaps and clustered highs: where the old search was wrong."""
    rng = np.random.default_rng(seed)
    s = rng.exponential(1.0, size=int(rng.integers(600, 900)))
    s[rng.random(s.size) < 0.05] += 5.0
    s[rng.random(s.size) < 0.02] = np.nan
    val = [s[: s.size // 2], s[s.size // 2 :]]
    n_scored = int(np.sum(~np.isnan(s)))
    result = threshold_for_false_alarm_rate(val, target_for_budget(budget, n_scored))
    assert count_events(val, result) <= budget
    assert result == brute_force(val, budget)


def test_threshold_stable_candidate_with_many_distinct_scores() -> None:
    """Thousands of distinct values; the answer must equal the brute-force stable threshold."""
    rng = np.random.default_rng(0)
    n = 3000
    s = rng.standard_normal(n)
    s[::7] += 4.0  # clusters of high values, so the event count is far from monotone in the threshold
    for budget in (0, 3, 25, 80, 200):
        got = threshold_for_false_alarm_rate([s], target_for_budget(budget, n))
        assert count_events([s], got) <= budget
        assert got == brute_force([s], budget)
