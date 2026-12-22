"""ADR 0012 recalibration on synthetic data: fold isolation, label budgets, exam untouched, site files."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import synthetic

from grid_evals.calibrate import Choice, Grid
from grid_evals.events import Track
from grid_evals.fusion import Anchors, Cascade, Single
from grid_evals.pipeline import Fitted, run_validation
from grid_evals.plan import Frozen, RecalPlan, SiteParams, ValidationPlan
from grid_evals.recal_report import SCORECARD_END, SCORECARD_START
from grid_evals.recalibrate import (
    ALL,
    EXAM_RULE,
    FA_FEEDBACK,
    SITE_ANCHOR,
    fa_feedback,
    file_events,
    prefix,
    run_recalibration,
)

T = datetime(2026, 1, 1, tzinfo=UTC)
FILES = ("test1", "test2")


def _track(labels: list[int], start_s: int = 0) -> Track:
    n = len(labels)
    ts = 1000 * np.arange(start_s, start_s + n, dtype=np.int64)
    return Track("f", ts, {"pca": np.zeros(n)}, np.array(labels, dtype=np.int64))


def test_prefix_holds_exactly_n_attacks_and_none_of_the_next() -> None:
    #            0  1  2  3  4  5  6  7  8  9 10 11
    first = _track([0, 1, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0])
    second = _track([0, 0, 1, 1, 0], start_s=100)
    tracks = [first, second]
    assert [(i, a, b) for i, a, b in file_events(tracks)] == [(0, 1, 2), (0, 7, 7), (1, 2, 3)]

    one = prefix(tracks, 1)
    assert one.events == 1
    assert len(one.tracks) == 1
    assert len(one.tracks[0]) == (2 + 1 + 7) // 2  # cut at the midpoint of the normal gap
    assert file_events(one.tracks) == [(0, 1, 2)]

    two = prefix(tracks, 2)  # attack 3 is in the next track: keep attack 2's whole track only
    assert len(two.tracks) == 1
    assert len(two.tracks[0]) == len(first)

    whole = prefix(tracks, None)
    assert whole.events == whole.events_in_file == 3
    assert prefix(tracks, 99).tracks == tracks
    with pytest.raises(ValueError, match="at least one"):
        prefix(tracks, 0)


def _validation_plan(root: Path, cfg: dict[str, Path]) -> ValidationPlan:
    return ValidationPlan.model_validate(
        {
            "name": "smoke",
            "dataset_version": "21.03",
            "data_root": str(root),
            "detectors": {k: str(v) for k, v in cfg.items()},
            "validation_splits": synthetic.VALIDATION,
            "heldout_splits": synthetic.HELDOUT,
            "grid": synthetic.small_grid(),
            "bootstrap_resamples": 1000,
        }
    )


def _reference_record(path: Path) -> Path:
    """A frozen-version run record without P1_D, so the new version 'adds' it."""
    record = {"pca": {"tags_used": ["P1_A", "P1_B", "P1_C"], "tags_dropped_constant": ["P1_CONST"]}}
    path.write_text(json.dumps({"detectors": record}))
    return path


def _recal_plan(frozen: Path, root: Path, cfg: dict[str, Path], tmp: Path) -> RecalPlan:
    f = Frozen.model_validate_json(frozen.read_text())
    scorecard = tmp / "scorecard.md"
    if not scorecard.exists():
        scorecard.write_text("# Scorecard\n\nExam row.\n")
    return RecalPlan.model_validate(
        {
            "name": "recal",
            "dataset_version": "21.03",
            "data_root": str(root),
            "detectors": {k: str(v) for k, v in cfg.items()},
            "reference_detectors": {k: str(v) for k, v in cfg.items()},
            "frozen": str(frozen),
            "expected_params_sha256": f.params_sha256(),
            "files": list(FILES),
            "budgets": [1],
            "grid": {**synthetic.small_grid(), "k_min": 0.25, "k_max": 8.0},
            "pair_k_steps": 4,
            "reference_record": str(_reference_record(tmp / "ref.json")),
            "results_dir": str(tmp / "results"),
            "sites_dir": str(tmp / "sites"),
            "scorecard": str(scorecard),
            "bootstrap_resamples": 1000,
        }
    )


@pytest.fixture(scope="module")
def frozen_run(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict[str, Path]]:
    base = tmp_path_factory.mktemp("frozen")
    root = synthetic.build(base / "hai")
    cfg = synthetic.configs(root, base / "configs", kinds=("pca", "cnn"))
    out = run_validation(_validation_plan(root, cfg), base / "runs", started=T)
    return out / "frozen.json", cfg


@pytest.fixture(scope="module")
def recal_run(
    tmp_path_factory: pytest.TempPathFactory, frozen_run: tuple[Path, dict[str, Path]]
) -> tuple[Path, Path, dict[str, Any]]:
    frozen, _ = frozen_run
    tmp = tmp_path_factory.mktemp("recal")
    root = synthetic.build(tmp / "hai")
    cfg = synthetic.configs(root, tmp / "configs", kinds=("pca", "cnn"))
    results = tmp / "results"
    results.mkdir()
    (results / "exam-21.03-abc.lock").write_text("spent\n")
    (results / "exam.json").write_text("{}\n")
    out = run_recalibration(_recal_plan(frozen, root, cfg, tmp), tmp / "runs", started=T)
    return out, tmp, json.loads((out / "report.json").read_text())


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"min_gap_s": 10**6}, "below the"),
        ({"expected_params_sha256": "0" * 64}, "sha256"),
        ({"name": "hai-exam"}, "belongs to an exam"),
        ({"dataset_version": "20.07"}, "one-shot exam"),
    ],
)
def test_the_study_refuses_a_plan_that(
    tmp_path: Path, frozen_run: tuple[Path, dict[str, Path]], change: dict[str, object], message: str
) -> None:
    root = synthetic.build(tmp_path / "hai")
    cfg = synthetic.configs(root, tmp_path / "configs", kinds=("pca", "cnn"))
    plan = _recal_plan(frozen_run[0], root, cfg, tmp_path).model_copy(update=change)
    with pytest.raises(ValueError, match=message):
        run_recalibration(plan, tmp_path / "runs", started=T)


def test_report_has_every_point_fold_and_pooled(recal_run: tuple[Path, Path, dict[str, Any]]) -> None:
    _, _, report = recal_run
    assert list(report["points"]) == [EXAM_RULE, SITE_ANCHOR, FA_FEEDBACK, "n=1", ALL]
    for entry in report["points"].values():
        assert set(entry["folds"]) == {"A", "B"}
        assert entry["pooled"]["pca"]["events"] == 4  # both evaluation files, two attacks each
    assert report["folds"] == {
        "A": {"calibrate": "test1", "evaluate": "test2"},
        "B": {"calibrate": "test2", "evaluate": "test1"},
    }
    assert report["points"]["n=1"]["folds"]["A"]["attacks_used"] == 1
    assert report["points"][ALL]["folds"]["A"]["attacks_used"] == 2
    assert report["file_gap_s"] >= 70
    assert set(report["ceiling"]) == set(FILES)
    assert report["diagnosis"]["tags"]["added"] == ["P1_D"]
    assert report["diagnosis"]["tags"]["shared_tags"] == 4
    assert len(report["diagnosis"]["events"]) == 4


def test_exam_rule_point_is_the_frozen_rule(
    recal_run: tuple[Path, Path, dict[str, Any]], frozen_run: tuple[Path, dict[str, Path]]
) -> None:
    _, _, report = recal_run
    frozen = Frozen.model_validate_json(frozen_run[0].read_text())
    for fold in ("A", "B"):
        chosen = report["points"][EXAM_RULE]["folds"][fold]["choices"]
        assert chosen == {k: v.model_dump(mode="json") for k, v in frozen.choices.items()}
    anchor = report["points"][SITE_ANCHOR]["folds"]["A"]["choices"]["pca"]["rule"]
    assert anchor["k"] == 1.0


def test_exam_lock_and_report_are_untouched(recal_run: tuple[Path, Path, dict[str, Any]]) -> None:
    _, tmp, _ = recal_run
    results = tmp / "results"
    assert (results / "exam-21.03-abc.lock").read_text() == "spent\n"
    assert (results / "exam.json").read_text() == "{}\n"
    assert sorted(p.name for p in results.iterdir()) == [
        "exam-21.03-abc.lock",
        "exam.json",
        "recal.json",
        "recal.md",
    ]
    assert "not the exam" in (results / "recal.md").read_text()


def test_site_files_read_as_frozen_and_as_site_params(recal_run: tuple[Path, Path, dict[str, Any]]) -> None:
    _, tmp, report = recal_run
    for fold, cal_file in (("A", "test1"), ("B", "test2")):
        text = (tmp / "sites" / f"hai-21.03-{cal_file}.json").read_text()
        site = SiteParams.model_validate_json(text)
        assert site.site_id == f"hai-21.03-{cal_file}"
        assert site.calibration.split == cal_file
        assert site.champion == "pca"
        as_frozen = Frozen.model_validate_json(text)  # Phase 4 can read both with one parser
        chosen = report["points"][ALL]["folds"][fold]["choices"]
        assert {k: v.model_dump(mode="json") for k, v in as_frozen.choices.items()} == chosen


def test_scorecard_block_is_written_once(
    recal_run: tuple[Path, Path, dict[str, Any]], frozen_run: tuple[Path, dict[str, Path]]
) -> None:
    _, tmp, _ = recal_run
    text = (tmp / "scorecard.md").read_text()
    assert text.startswith("# Scorecard\n\nExam row.\n")
    assert text.count(SCORECARD_START) == text.count(SCORECARD_END) == 1
    assert "21.03 recalibrated (not the exam), n=all" in text


def test_fold_choices_do_not_depend_on_the_evaluation_file(
    tmp_path: Path,
    recal_run: tuple[Path, Path, dict[str, Any]],
    frozen_run: tuple[Path, dict[str, Path]],
) -> None:
    """Fold A calibrates on test1: changing test2's attacks must leave every fold-A choice unchanged."""
    _, _, report = recal_run
    attacks = dict(synthetic.DEFAULT_ATTACKS)
    attacks["test2"] = [(100, 500, "P1_D", 200.0), (900, 950, "P1_A", -9.0)]
    root = synthetic.build(tmp_path / "hai", attacks)
    cfg = synthetic.configs(root, tmp_path / "configs", kinds=("pca", "cnn"))
    other = run_recalibration(_recal_plan(frozen_run[0], root, cfg, tmp_path), tmp_path / "runs", started=T)
    again = json.loads((other / "report.json").read_text())
    for label, entry in report["points"].items():
        assert again["points"][label]["folds"]["A"]["choices"] == entry["folds"]["A"]["choices"], label


def _fitted_for(tail_scores: list[float]) -> Fitted:
    scores = np.array(tail_scores)
    tail = [Track("tail", 1000 * np.arange(len(tail_scores), dtype=np.int64), {"pca": scores, "cnn": scores})]
    anchors = Anchors(threshold={"pca": 1.0, "cnn": 1.0}, log_mean={"pca": 0.0}, log_std={"pca": 1.0})
    return Fitted({}, tail, anchors)


def _spiky(n: int, spikes: dict[int, float], attack: tuple[int, int] | None = None) -> Track:
    scores = np.zeros(n)
    for i, v in spikes.items():
        scores[i] = v
    labels = np.zeros(n, dtype=np.int64)
    if attack is not None:
        labels[attack[0] : attack[1]] = 1
    return Track("cal", 1000 * np.arange(n, dtype=np.int64), {"pca": scores}, labels)


GRID = Grid(k_min=1.0, k_max=8.0, k_steps=4)  # k = 1, 2, 4, 8


def test_fa_feedback_takes_the_lowest_k_whose_neighbours_meet_the_budget() -> None:
    # One day of normal time, spikes at 1.5 and 3: k = 1 -> 2 FAs, k = 2 -> 1, k = 4 and 8 -> 0.
    day = 86_400
    cal_track = _spiky(day, {10: 1.5, 5000: 3.0, 9000: 50.0}, attack=(8990, 9010))
    fitted = _fitted_for([0.0] * 100)
    frozen = {
        "pca": Choice(
            name="pca",
            rule=Single(detector="pca", k=0.5),
            val_f1=0,
            val_f1_guarded=0,
            val_false_alarms_per_day=0,
            feasible=True,
        )
    }
    chosen = fa_feedback(frozen, [cal_track], fitted, GRID)["pca"]
    # k = 2 meets the budget but its neighbour k = 1 does not; k = 4 is the first whose neighbours all do.
    assert isinstance(chosen.rule, Single)
    assert chosen.rule.k == pytest.approx(4.0)
    assert chosen.feasible


def test_fa_feedback_falls_back_to_the_largest_k_and_says_so() -> None:
    cal_track = _spiky(86_400, {i: 100.0 for i in range(0, 86_400, 3600)})
    frozen = {
        "pca": Choice(
            name="pca",
            rule=Single(detector="pca", k=0.5),
            val_f1=0,
            val_f1_guarded=0,
            val_false_alarms_per_day=0,
            feasible=True,
        )
    }
    chosen = fa_feedback(frozen, [cal_track], _fitted_for([0.0] * 100), GRID)["pca"]
    assert isinstance(chosen.rule, Single)
    assert chosen.rule.k == pytest.approx(8.0)
    assert not chosen.feasible


def test_fa_feedback_moves_only_the_tripwire_of_a_cascade() -> None:
    n = 86_400
    track = Track(
        "cal",
        1000 * np.arange(n, dtype=np.int64),
        {"pca": np.zeros(n), "cnn": np.zeros(n)},
        np.zeros(n, dtype=np.int64),
    )
    fitted = _fitted_for([0.0] * 100)
    rule = Cascade(k_tripwire=0.5, k_confirm=0.7, window=60)
    frozen = {
        "cascade": Choice(
            name="cascade", rule=rule, val_f1=0, val_f1_guarded=0, val_false_alarms_per_day=0, feasible=True
        )
    }
    chosen = fa_feedback(frozen, [track], fitted, GRID)["cascade"].rule
    assert isinstance(chosen, Cascade)
    assert (chosen.k_confirm, chosen.window) == (0.7, 60)
    assert chosen.k_tripwire == pytest.approx(1.0)
