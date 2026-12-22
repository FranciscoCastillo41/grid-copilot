"""The drift study behind ADR 0027, on cases worked by hand."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from grid_model.config import PCAConfig, load_config

import grid_evals.care_drift as care_drift
from grid_evals.care import SEED, score_machine
from grid_evals.care_data import FloatArray, Machine
from grid_evals.care_drift import (
    FIRST_HALF,
    MEANING,
    OFFSET_CORRECTED,
    STATIC,
    Severity,
    auc,
    severity,
    summarise,
    variants,
)
from grid_evals.plan import resolve

PCA_CONFIG = resolve(Path("model/configs/pca.yaml"))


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


def _machine(shift: FloatArray) -> dict[str, FloatArray]:
    """Three linked sensors; `shift` is added to the second one over 1000 prediction rows, window from 400."""
    rng = np.random.default_rng(0)
    wind = 8 + 3 * np.sin(np.arange(6000) / 50) + rng.normal(0, 0.3, 6000)
    rows = np.column_stack([wind, 2 * wind + rng.normal(0, 0.3, 6000), 5 * wind + rng.normal(0, 0.3, 6000)])
    prediction = rows[5000:].copy()
    prediction[:, 1] += shift
    config = PCAConfig(kind="pca", explained_variance=0.99)
    return variants(rows[:5000], prediction, np.arange(1000) < 400, ["a", "b", "c"], config)


def test_static_is_the_exams_own_score() -> None:
    """`variants` repeats the exam's fit to reach the residuals; the two must not part ways."""
    rng = np.random.default_rng(1)
    rows = rng.normal(size=(6000, 3)) @ rng.normal(size=(3, 5)) + rng.normal(scale=0.1, size=(6000, 5))
    tags = ["a", "b", "c", "d", "e"]
    train, prediction = rows[:5000], rows[5000:]
    row_id = np.arange(1000)
    machine = Machine("B", 1, 1, tags, train, prediction, row_id, row_id / 6, incomplete=0)
    exam = score_machine(machine, {"pca": PCA_CONFIG}).scores["pca"]
    loaded = load_config(PCA_CONFIG)
    assert loaded.seed == SEED
    assert isinstance(loaded.model, PCAConfig)
    study = variants(train, prediction, row_id < 400, tags, loaded.model)[STATIC]
    np.testing.assert_allclose(study, exam, rtol=1e-9)


def test_drift_present_before_the_window_is_corrected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(care_drift, "OFFSET_ROWS", 300)
    scores = _machine(np.full(1000, 12.0))
    assert set(scores) == set(MEANING)
    assert np.median(scores[STATIC][400:]) > 3
    assert np.median(scores[FIRST_HALF][400:]) > 3
    assert np.median(scores[OFFSET_CORRECTED][400:]) < 1


def test_a_lasting_fault_that_starts_with_the_window_is_not_erased(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(care_drift, "OFFSET_ROWS", 300)
    scores = _machine(np.where(np.arange(1000) < 400, 0.0, 12.0))
    assert np.median(scores[OFFSET_CORRECTED][400:]) > 3


def test_summary_pairs_every_variant_with_static() -> None:
    def item(i: int, fault: bool) -> Severity:
        good, coin = (2.0 if fault else 1.0), 1.0
        return Severity(
            "B", i, i % 5, fault,
            {STATIC: coin, OFFSET_CORRECTED: good, FIRST_HALF: coin},
            {STATIC: 0.9, OFFSET_CORRECTED: 0.0, FIRST_HALF: 0.5},
            {STATIC: True, OFFSET_CORRECTED: fault, FIRST_HALF: False},
        )  # fmt: skip

    summary = summarise([item(i, i % 2 == 0) for i in range(20)], 200)
    assert summary[OFFSET_CORRECTED].auc == 1.0
    assert summary[OFFSET_CORRECTED].minus_static_ci95 == (0.5, 0.5)
    assert summary[STATIC].healthy_mostly_on == 10
    assert (summary[STATIC].healthy_alarmed, summary[OFFSET_CORRECTED].healthy_alarmed) == (10, 0)
    assert summary[OFFSET_CORRECTED].faults_alarmed == 10
    assert summary[OFFSET_CORRECTED].auc_by_farm == {"B": 1.0}
    assert summary[FIRST_HALF].healthy_mostly_on == 0
