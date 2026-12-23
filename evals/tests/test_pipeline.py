from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import polars as pl
import pytest
import synthetic
from grid_model.data import RELEASES_READ

import grid_evals.pipeline as pipeline_module
from grid_evals.events import Track
from grid_evals.metrics import Interval, Summary, summarise
from grid_evals.pipeline import (
    champion,
    check_same_hyperparameters,
    fit_all,
    read_labels,
    run_exam,
    run_validation,
    seed_study,
)
from grid_evals.plan import ExamPlan, Frozen, ValidationPlan, load_plan, resolve

T = datetime(2026, 1, 1, tzinfo=UTC)
CONFIGS = resolve(Path("evals/configs"))
RESULTS = resolve(Path("evals/results"))


class StopRunError(Exception):
    """Ends a run at the point a test wants to look at."""


def _stop(*_: object) -> None:
    raise StopRunError


@pytest.fixture(autouse=True)
def clean_tree(monkeypatch: pytest.MonkeyPatch) -> None:
    """An exam refuses a dirty tree and files outside git; the tree is dirty while someone edits this file."""
    monkeypatch.setattr(pipeline_module, "git_state", lambda: {"git_sha": "0" * 40, "git_dirty": False})
    monkeypatch.setattr(pipeline_module, "check_committed", synthetic.all_committed)


def _plan(root: Path, cfg: dict[str, Path]) -> ValidationPlan:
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


@pytest.fixture(scope="module")
def validation_run(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path, dict[str, Path]]:
    base = tmp_path_factory.mktemp("val")
    root = synthetic.build(base / "hai")
    cfg = synthetic.configs(root, base / "configs")
    return run_validation(_plan(root, cfg), base / "runs", started=T), root, cfg


def test_validation_writes_report_and_frozen(validation_run: tuple[Path, Path, dict[str, Path]]) -> None:
    out, _, _ = validation_run
    report = json.loads((out / "report.json").read_text())
    frozen = Frozen.model_validate_json((out / "frozen.json").read_text())
    assert set(frozen.choices) == {"pca", "cnn", "zscore", "cascade", "and", "blend"}
    assert frozen.champion is not None
    assert set(report["piles"]) == {"validation", "heldout"}
    assert report["params_sha256"] == frozen.params_sha256()
    assert frozen.hyperparameters_sha256 is not None
    assert set(frozen.hyperparameters_sha256) == {"pca", "cnn", "zscore"}
    held = report["piles"]["heldout"]["pca"]
    assert held["events"] == 3
    assert (out / "report.md").read_text().startswith("# Eval report")


def test_heldout_labels_are_read_only_after_parameters_are_frozen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = synthetic.build(tmp_path / "hai")
    cfg = synthetic.configs(root, tmp_path / "configs", kinds=("pca", "cnn"))
    runs = tmp_path / "runs"
    events: list[str] = []
    real = pipeline_module.read_labels

    def recording(data_root: Path, version: str, tracks: list[Track]) -> list[Track]:
        splits = sorted({t.split for t in tracks})
        frozen_exists = any(runs.glob("*/frozen_params.json"))
        events.append(f"{','.join(splits)}:{'frozen' if frozen_exists else 'open'}")
        return real(data_root, version, tracks)

    monkeypatch.setattr(pipeline_module, "read_labels", recording)
    run_validation(_plan(root, cfg), runs, started=T)
    assert events == ["test2,test4:open", "test1,test3:frozen"]


def test_frozen_parameters_do_not_depend_on_heldout_data(
    tmp_path: Path, validation_run: tuple[Path, Path, dict[str, Path]]
) -> None:
    """Different held-out attacks must leave every frozen parameter unchanged."""
    out, _, _ = validation_run
    attacks = dict(synthetic.DEFAULT_ATTACKS)
    attacks["test1"] = [(100, 400, "P1_D", 200.0)]
    attacks["test3"] = []
    root = synthetic.build(tmp_path / "hai", attacks)
    cfg = synthetic.configs(root, tmp_path / "configs")
    other = run_validation(_plan(root, cfg), tmp_path / "runs", started=T)
    a = json.loads((out / "frozen_params.json").read_text())["choices"]
    b = json.loads((other / "frozen_params.json").read_text())["choices"]
    assert a == b


def _exam_plan(out: Path, root: Path, cfg: dict[str, Path], tmp: Path, **overrides: object) -> ExamPlan:
    frozen = Frozen.model_validate_json((out / "frozen.json").read_text())
    raw: dict[str, object] = {
        "name": "exam",
        "dataset_version": "21.03",
        "data_root": str(root),
        "detectors": {k: str(v) for k, v in cfg.items()},
        "exam_splits": synthetic.HELDOUT,
        "frozen": str(out / "frozen.json"),
        "expected_params_sha256": frozen.params_sha256(),
        "reference_detectors": {k: str(v) for k, v in cfg.items()},
        "results_dir": str(tmp / "results"),
        "bootstrap_resamples": 1000,
    }
    return ExamPlan.model_validate({**raw, **overrides})


def test_exam_runs_once(tmp_path: Path, validation_run: tuple[Path, Path, dict[str, Path]]) -> None:
    out, root, cfg = validation_run
    plan = _exam_plan(out, root, cfg, tmp_path)
    first = run_exam(plan, tmp_path / "exam", started=T)
    report = json.loads((first / "report.json").read_text())
    assert set(report["piles"]["exam"]) == {"pca", "cnn", "zscore", "cascade", "and", "blend"}
    assert (tmp_path / "results" / "exam.json").exists()
    assert len(list((tmp_path / "results").glob("*.lock"))) == 1
    with pytest.raises(RuntimeError, match="spent"):
        run_exam(plan, tmp_path / "exam", started=T)
    # A fresh artifacts directory (e.g. a new clone) is still refused: the committed lock counts.
    with pytest.raises(RuntimeError, match="spent"):
        run_exam(plan, tmp_path / "elsewhere", started=T)


def test_exam_refuses_changed_frozen_parameters(
    tmp_path: Path, validation_run: tuple[Path, Path, dict[str, Path]]
) -> None:
    out, root, cfg = validation_run
    plan = _exam_plan(out, root, cfg, tmp_path, expected_params_sha256="0" * 64)
    with pytest.raises(ValueError, match="sha256"):
        run_exam(plan, tmp_path / "exam", started=T)
    assert not (tmp_path / "results").exists()


def test_exam_refuses_changed_hyperparameters(
    tmp_path: Path, validation_run: tuple[Path, Path, dict[str, Path]]
) -> None:
    out, root, cfg = validation_run
    changed = tmp_path / "pca.yaml"
    changed.write_text(cfg["pca"].read_text().replace("explained_variance: 0.99", "explained_variance: 0.95"))
    plan = _exam_plan(
        out, root, cfg, tmp_path, detectors={**{k: str(v) for k, v in cfg.items()}, "pca": str(changed)}
    )
    with pytest.raises(ValueError, match="pca"):
        run_exam(plan, tmp_path / "exam", started=T)


def test_a_renamed_exam_plan_is_refused_unless_it_says_it_is_not_a_clean_test(
    tmp_path: Path, validation_run: tuple[Path, Path, dict[str, Path]], monkeypatch: pytest.MonkeyPatch
) -> None:
    out, root, cfg = validation_run
    results = tmp_path / "results"
    results.mkdir()
    spent = results / "exam-21.03-0123456789ab.lock"
    spent.write_text("{}\n")
    monkeypatch.setattr(pipeline_module, "fit_all", _stop)
    renamed = _exam_plan(out, root, cfg, tmp_path, name="second-try")
    with pytest.raises(RuntimeError, match="spent"):
        run_exam(renamed, tmp_path / "exam", started=T)
    with pytest.raises(StopRunError):
        run_exam(renamed.model_copy(update={"post_exam": True}), tmp_path / "exam", started=T)


@pytest.mark.parametrize(
    ("plan_file", "spent"),
    [
        ("hai-23.05-exam.yaml", True),
        ("hai-22.04-layered-exam.yaml", True),
        ("hai-23.05-layered-post-exam.yaml", False),
        ("hai-20.07-graph-exam.yaml", False),
    ],
)
@pytest.mark.parametrize("rename", [False, True])
def test_committed_exam_plans_against_the_committed_locks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, plan_file: str, spent: bool, rename: bool
) -> None:
    monkeypatch.setattr(pipeline_module, "fit_all", _stop)
    plan = load_plan(CONFIGS / plan_file, ExamPlan)
    if rename:
        plan = plan.model_copy(update={"name": "another-name"})
    with pytest.raises(RuntimeError if spent else StopRunError, match="spent" if spent else None):
        run_exam(plan, tmp_path / "runs", started=T)


def test_the_releases_open_to_other_runs_are_the_ones_whose_exam_is_spent() -> None:
    exams = [load_plan(p, ExamPlan) for p in CONFIGS.glob("*-exam.yaml")]
    versions = {plan.dataset_version for plan in exams}
    assert "20.07" in versions
    locked = {v for v in versions if any(RESULTS.glob(f"*-{v}-*.lock"))}
    assert set(RELEASES_READ) == {"21.03"} | locked  # 21.03 is the development release


def test_a_release_waiting_for_its_exam_cannot_be_validated_on(
    tmp_path: Path, validation_run: tuple[Path, Path, dict[str, Path]]
) -> None:
    out, root, cfg = validation_run
    plan = _plan(root, cfg).model_copy(update={"dataset_version": "20.07"})
    frozen = Frozen.model_validate_json((out / "frozen.json").read_text())
    with pytest.raises(ValueError, match="one-shot exam"):
        run_validation(plan, tmp_path / "runs", started=T)
    with pytest.raises(ValueError, match="one-shot exam"):
        seed_study(plan, frozen, [7], tmp_path / "runs")
    assert not (tmp_path / "runs").exists()


def test_the_exam_locks_before_it_reads_labels(
    tmp_path: Path, validation_run: tuple[Path, Path, dict[str, Path]], monkeypatch: pytest.MonkeyPatch
) -> None:
    out, root, cfg = validation_run
    plan = _exam_plan(out, root, cfg, tmp_path)
    monkeypatch.setattr(pipeline_module, "read_labels", _stop)
    with pytest.raises(StopRunError):
        run_exam(plan, tmp_path / "exam", started=T)
    with pytest.raises(RuntimeError, match="spent"):
        run_exam(plan, tmp_path / "exam", started=T)


@pytest.mark.parametrize("dirty", [True, None])  # None: git could not be read
def test_the_exam_refuses_a_dirty_or_unknown_tree(
    tmp_path: Path,
    validation_run: tuple[Path, Path, dict[str, Path]],
    monkeypatch: pytest.MonkeyPatch,
    dirty: bool | None,
) -> None:
    out, root, cfg = validation_run
    monkeypatch.setattr(pipeline_module, "git_state", lambda: {"git_sha": "0" * 40, "git_dirty": dirty})
    with pytest.raises(RuntimeError, match="commit first"):
        run_exam(_exam_plan(out, root, cfg, tmp_path), tmp_path / "exam", started=T)
    assert not (tmp_path / "results").exists()


def test_the_exam_wants_its_frozen_file_and_configs_committed(
    tmp_path: Path, validation_run: tuple[Path, Path, dict[str, Path]], monkeypatch: pytest.MonkeyPatch
) -> None:
    out, root, cfg = validation_run
    asked: list[Path] = []

    def refuse(paths: list[Path]) -> None:
        asked.extend(paths)
        raise StopRunError

    monkeypatch.setattr(pipeline_module, "check_committed", refuse)
    with pytest.raises(StopRunError):
        run_exam(_exam_plan(out, root, cfg, tmp_path), tmp_path / "exam", started=T)
    assert set(asked) == {out / "frozen.json", *cfg.values()}
    assert not (tmp_path / "exam").exists()


def test_the_exam_needs_a_champion(
    tmp_path: Path, validation_run: tuple[Path, Path, dict[str, Path]]
) -> None:
    out, root, cfg = validation_run
    plan = _exam_plan(out, root, cfg, tmp_path, frozen=str(out / "frozen_params.json"))
    with pytest.raises(ValueError, match="no champion"):
        run_exam(plan, tmp_path / "exam", started=T)


def test_exam_refuses_hyperparameters_changed_in_both_configs_after_freezing(
    tmp_path: Path, validation_run: tuple[Path, Path, dict[str, Path]]
) -> None:
    out, root, cfg = validation_run
    changed = tmp_path / "pca.yaml"
    changed.write_text(cfg["pca"].read_text().replace("explained_variance: 0.99", "explained_variance: 0.95"))
    both = {**{k: str(v) for k, v in cfg.items()}, "pca": str(changed)}
    plan = _exam_plan(out, root, cfg, tmp_path, detectors=both, reference_detectors=both)
    with pytest.raises(ValueError, match="pca: hyperparameters differ"):
        run_exam(plan, tmp_path / "exam", started=T)


@pytest.mark.parametrize("path", sorted(resolve(Path("evals/frozen")).glob("hai-21.03*.json")), ids=str)
def test_files_frozen_before_the_hyperparameter_record_keep_their_hash(path: Path) -> None:
    frozen = Frozen.model_validate_json(path.read_text())
    report = RESULTS / ("hai-21.03-validation.json" if path.stem == "hai-21.03" else path.name)
    assert frozen.hyperparameters_sha256 is None
    assert frozen.params_sha256() == json.loads(report.read_text())["params_sha256"]


def test_detector_names_must_match_the_reference() -> None:
    with pytest.raises(ValueError, match="reference detectors"):
        check_same_hyperparameters({}, {"pca": Path("pca.yaml")})


def test_detectors_must_share_the_data_and_the_split(tmp_path: Path) -> None:
    root = synthetic.build(tmp_path / "hai")
    cfg = synthetic.configs(root, tmp_path / "configs", kinds=("pca", "zscore"))
    with pytest.raises(ValueError, match="reads"):
        fit_all(cfg, root, "22.04")
    cfg["zscore"].write_text(cfg["zscore"].read_text().replace("val_fraction: 0.25", "val_fraction: 0.3"))
    with pytest.raises(ValueError, match="train tail differs"):
        fit_all(cfg, root, "21.03")


def test_labels_must_cover_every_scored_second(tmp_path: Path) -> None:
    root = synthetic.build(tmp_path / "hai")
    first = synthetic.T0_MS + 1000 * 6000  # test1 starts here
    early = Track("test1", first + 1000 * np.arange(-5, 5, dtype=np.int64), {})
    with pytest.raises(ValueError, match="do not cover"):
        read_labels(root, "21.03", [early])


def test_null_labels_are_not_read_as_normal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stamps = 1000 * np.arange(3, dtype=np.int64)

    class Frame:
        def labels(self) -> pl.DataFrame:
            return pl.DataFrame({"timestamp": stamps, "attack": [0, None, 1]})

    def frame(*_: object) -> Frame:
        return Frame()

    monkeypatch.setattr(pipeline_module, "open_split", frame)
    with pytest.raises(ValueError, match="null labels"):
        read_labels(tmp_path, "21.03", [Track("test1", stamps, {})])


def _summary(f1: tuple[float, float, float], false_alarms: float) -> Summary:
    track = Track("t", 1000 * np.arange(3, dtype=np.int64), {}, np.array([0, 1, 0], dtype=np.int64))
    lo, value, hi = f1
    return summarise([track], [np.zeros(3, dtype=bool)], resamples=1000).model_copy(
        update={
            "etapr_f1": Interval(value=value, lo=lo, hi=hi),
            "false_alarms_per_day": Interval(value=false_alarms, lo=None, hi=None),
        }
    )


@pytest.mark.parametrize(
    ("f1", "false_alarms", "winner"),
    [
        ((0.8, 0.9, 1.0), 2.0, "blend"),  # clearly better
        ((0.4, 0.6, 0.8), 0.5, "blend"),  # intervals overlap, fewer false alarms
        ((0.4, 0.6, 0.8), 2.0, "pca"),  # intervals overlap, more false alarms
        ((0.1, 0.2, 0.25), 0.5, "pca"),  # clearly worse, however quiet
    ],
)
def test_champion_rule(f1: tuple[float, float, float], false_alarms: float, winner: str) -> None:
    summaries = {"blend": _summary(f1, false_alarms), "pca": _summary((0.3, 0.5, 0.7), 1.0)}
    assert champion(summaries, "blend")[0] == winner


def test_seed_study_of_a_detector_without_training_epochs(
    tmp_path: Path, validation_run: tuple[Path, Path, dict[str, Path]]
) -> None:
    out, root, cfg = validation_run
    frozen = Frozen.model_validate_json((out / "frozen.json").read_text())
    run = seed_study(_plan(root, cfg), frozen, [7], tmp_path / "runs", detector="pca")
    rows = json.loads((run / "seeds.json").read_text())
    assert [(r["point"], r["epochs"]) for r in rows] == [("phase2 k=1", None), ("frozen", None)]
