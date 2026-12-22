"""The drift study behind ADR 0027, on cases worked by hand."""

from __future__ import annotations

import numpy as np
from grid_model.config import PCAConfig

from grid_evals.care_drift import (
    FIRST_HALF,
    MEANING,
    OFFSET_REMOVED,
    STATIC,
    Severity,
    auc,
    severity,
    summarise,
    variants,
)


def test_severity_is_the_highest_line_that_still_alarms_in_the_window() -> None:
    scores = np.concatenate([np.full(100, 0.1), np.full(100, 5.0), np.full(300, 0.1)])
    inside = np.zeros(500, dtype=np.bool_)
    inside[100:200] = True
    assert 4.5 < severity(scores, inside) < 5.0
    late = np.zeros(500, dtype=np.bool_)
    late[400:] = True  # the counter is back at 0 by then
    assert severity(scores, late) == 0.0


def test_auc_by_hand() -> None:
    fault = np.array([True, True, False, False])
    assert auc(np.array([3.0, 1.0, 1.0, 0.0]), fault) == (1 + 1 + 0.5 + 1) / 4


def test_removing_the_offset_silences_a_shifted_sensor() -> None:
    rng = np.random.default_rng(0)
    wind = 8 + 3 * np.sin(np.arange(6000) / 50) + rng.normal(0, 0.3, 6000)
    rows = np.column_stack([wind, 2 * wind + rng.normal(0, 0.3, 6000), 5 * wind + rng.normal(0, 0.3, 6000)])
    train, prediction = rows[:5000], rows[5000:] + np.array([0.0, 12.0, 0.0])
    scores = variants(train, prediction, ["a", "b", "c"], PCAConfig(kind="pca", explained_variance=0.99))
    assert set(scores) == set(MEANING)
    assert np.median(scores[STATIC]) > 3
    assert np.median(scores[FIRST_HALF]) > 3
    assert np.median(scores[OFFSET_REMOVED]) < 1


def test_summary_pairs_every_variant_with_static() -> None:
    def item(i: int, fault: bool) -> Severity:
        good, coin = (2.0 if fault else 1.0), 1.0
        return Severity(
            "B", i, i % 5, fault,
            {STATIC: coin, OFFSET_REMOVED: good, FIRST_HALF: coin},
            {STATIC: 0.9, OFFSET_REMOVED: 0.0, FIRST_HALF: 0.5},
        )  # fmt: skip

    summary = summarise([item(i, i % 2 == 0) for i in range(20)], 200)
    assert summary[OFFSET_REMOVED].auc == 1.0
    assert summary[OFFSET_REMOVED].minus_static_ci95 == (0.5, 0.5)
    assert summary[STATIC].healthy_mostly_on == 10
    assert summary[FIRST_HALF].healthy_mostly_on == 0
