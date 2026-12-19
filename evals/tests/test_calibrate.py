from __future__ import annotations

import numpy as np

from grid_evals.calibrate import Grid, calibrate_single
from grid_evals.events import Track
from grid_evals.fusion import Anchors, Single


def test_knife_edge_guard_prefers_a_stable_line() -> None:
    """A line whose lower neighbour breaks the false-alarm budget is not chosen, however good it looks."""
    n = 400
    labels = np.zeros(n, dtype=np.int64)
    labels[100:120] = 1
    score = np.full(n, 0.5)
    score[100:120] = 3.0
    score[300:302] = 1.5  # normal burst: alarms at k = 1 only
    val = [Track("v", np.arange(n, dtype=np.int64) * 1000, {"cnn": score}, labels)]
    tail = [Track("tail", np.arange(86_400 // 4, dtype=np.int64) * 1000, {"cnn": np.full(86_400 // 4, 0.5)})]
    anchors = Anchors(threshold={"cnn": 1.0}, log_mean={}, log_std={})
    grid = Grid(k_min=1.0, k_max=4.0, k_steps=3, false_alarm_budget_per_day=1.0)
    choice = calibrate_single("cnn", val, tail, anchors, grid)
    # Normal time: 380 s + 21 600 s = 22 000 s; one burst = ~3.9 FA/day > budget, so k = 1 is infeasible,
    # and k = 2 (neighbour of 1) is infeasible under the guard too. Only k = 4 is left: it misses the attack
    # (3.0 < 4.0), F1 0, but it is the only line whose whole neighbourhood meets the budget.
    assert isinstance(choice.rule, Single)
    assert choice.rule.k == 4.0
    assert choice.feasible


def test_without_the_burst_the_middle_line_wins() -> None:
    n = 400
    labels = np.zeros(n, dtype=np.int64)
    labels[100:120] = 1
    score = np.full(n, 0.5)
    score[100:120] = 3.0
    val = [Track("v", np.arange(n, dtype=np.int64) * 1000, {"cnn": score}, labels)]
    tail = [Track("tail", np.arange(1000, dtype=np.int64) * 1000, {"cnn": np.full(1000, 0.5)})]
    anchors = Anchors(threshold={"cnn": 1.0}, log_mean={}, log_std={})
    grid = Grid(k_min=1.0, k_max=4.0, k_steps=3)
    choice = calibrate_single("cnn", val, tail, anchors, grid)
    # k = 1 and 2 both catch the attack exactly (F1 1) but k = 1's guarded F1 includes k = 2: tie at 1.0;
    # k = 2's neighbourhood includes k = 4 (F1 0). So the guarded best is k = 1.
    assert isinstance(choice.rule, Single)
    assert choice.rule.k == 1.0
    assert choice.val_f1 == 1.0
