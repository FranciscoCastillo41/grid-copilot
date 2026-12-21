"""ADR 0023: the looser scoring on hand-worked cases, and the challenger's run on synthetic data."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest
import synthetic

import grid_evals.pipeline as pipeline_module
from grid_evals.autoencoder import (
    ChallengerPlan,
    LooseScoring,
    loose_line,
    loose_result,
    run_challenger_validation,
)
from grid_evals.events import Track
from grid_evals.plan import Frozen, resolve

T = datetime(2026, 1, 1, tzinfo=UTC)
LOOSE = LooseScoring(quantile=0.5, window_s=5)


def _track(score: np.ndarray, attacks: list[tuple[int, int]]) -> Track:
    labels = np.zeros(score.size, dtype=np.int64)
    for first, last in attacks:
        labels[first : last + 1] = 1
    return Track("t", np.arange(score.size, dtype=np.int64) * 1000, {"d": score}, labels)


def test_loose_result_hand_case() -> None:
    """Attacks [10, 14], [30, 34], [50, 54], windows of 5 s. Alarms: 12 (inside, delay 2),
    38 (4 s after the end: its window still holds second 34, delay 8), 59 (5 s after: too late, missed)."""
    score = np.zeros(80)
    score[[12, 38, 59]] = 2.0
    r = loose_result([_track(score, [(10, 14), (30, 34), (50, 54)])], "d", 1.0, LOOSE)
    assert (r.events, r.caught, r.median_delay_s) == (3, 2, 5.0)
    # Strict false alarms: 38 and 59 overlap no attack second; 65 of 80 seconds are normal.
    assert r.false_alarms_per_day == pytest.approx(2 / 65 * 86_400)


def test_loose_line_leaves_out_windows_that_touch_an_attack() -> None:
    score = np.ones(40)
    score[:4] = np.nan  # warm-up
    score[10:19] = 100.0  # attack [10, 14] and the 4 s whose window still holds it
    score[30:] = 3.0
    assert loose_line([_track(score, [(10, 14)])], "d", LOOSE) == 1.0  # 17 ones, 10 threes
    assert loose_line([_track(score, [(10, 14)])], "d", LooseScoring(quantile=0.99, window_s=5)) == 3.0


def test_run_declares_the_best_version_and_freezes_before_heldout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = synthetic.build(tmp_path / "hai")
    cfg = synthetic.configs(root, tmp_path / "configs", kinds=("pca", "lstm_ae", "zscore"))
    reference = resolve(Path("evals/frozen/hai-21.03.json"))
    raw = {
        "name": "smoke-lstm",
        "dataset_version": "21.03",
        "data_root": str(root),
        "detectors": {k: str(v) for k, v in cfg.items()},
        "challengers": ["lstm_ae", "zscore"],
        "reference_frozen": str(reference),
        "validation_splits": synthetic.VALIDATION,
        "heldout_splits": synthetic.HELDOUT,
        "grid": synthetic.small_grid(),
        "bootstrap_resamples": 1000,
        "protocol": "ADR 0023",
        "heldout_label": "heldout (fourth look)",
        "loose": {"quantile": 0.995, "window_s": 8},
    }
    runs = tmp_path / "runs"
    events: list[str] = []
    real = pipeline_module.read_labels

    def recording(data_root: Path, version: str, tracks: list[Track]) -> list[Track]:
        frozen = any(runs.glob("*/frozen_params.json"))
        events.append(f"{','.join(sorted({t.split for t in tracks}))}:{'frozen' if frozen else 'open'}")
        return real(data_root, version, tracks)

    monkeypatch.setattr("grid_evals.layered.read_labels", recording)
    out = run_challenger_validation(ChallengerPlan.model_validate(raw), runs, started=T)
    assert events == ["test2,test4:open", "test1,test3:frozen"]

    frozen = Frozen.model_validate_json((out / "frozen.json").read_text())
    assert frozen.choices["pca"] == Frozen.model_validate_json(reference.read_text()).choices["pca"]
    declared = frozen.best_fusion
    other = ({"lstm_ae", "zscore"} - {declared}).pop()
    assert frozen.choices[declared].val_f1_guarded >= frozen.choices[other].val_f1_guarded
    report = json.loads((out / "report.json").read_text())
    piles = report["loose_scoring"]["piles"]
    assert set(piles) == {"validation", "heldout (fourth look)"}
    assert set(piles["validation"]) == {"pca", "lstm_ae", "zscore"}
    assert "Looser scoring" in (out / "report.md").read_text()

    with pytest.raises(ValueError, match="nope"):
        run_challenger_validation(
            ChallengerPlan.model_validate(raw | {"challengers": ["nope"]}), runs, started=T
        )
