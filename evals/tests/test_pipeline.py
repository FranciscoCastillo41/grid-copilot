from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
import synthetic

import grid_evals.pipeline as pipeline_module
from grid_evals.events import Track
from grid_evals.pipeline import run_exam, run_validation
from grid_evals.plan import ExamPlan, Frozen, ValidationPlan

T = datetime(2026, 1, 1, tzinfo=UTC)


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
