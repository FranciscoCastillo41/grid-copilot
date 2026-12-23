"""ADR 0029: choosing the line, naming the loop, and the develop and exam runs on synthetic data."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import synthetic
import yaml

import grid_evals.checks as checks_module
from grid_evals import pipeline
from grid_evals.checks import (
    ChecksFrozen,
    ChecksPlan,
    EventRow,
    check_alarms,
    export_checks,
    naming,
    run_checks_develop,
    run_checks_exam,
    run_checks_naming,
)
from grid_evals.plan import resolve


class StopRunError(Exception):
    """Raised in place of reading any plant data."""


def _row(*, caught: bool, named: str | None) -> EventRow:
    return EventRow(
        split="t",
        start_s=0,
        seconds=10,
        caught=caught,
        pca_caught=False,
        delay_s=0 if caught else None,
        named=named,
        check=None,
        by_hold_only=False,
    )


def test_an_alarm_lasts_as_long_as_its_error_plus_the_hold() -> None:
    ratios = np.array([[0.0, 0.0], [2.0, 0.0], [0.0, 1.6], [0.0, 0.0], [0.0, 0.0], [0.0, 0.0]])
    assert check_alarms([ratios], 1.5, 0)[0].tolist() == [False, True, True, False, False, False]
    assert check_alarms([ratios], 1.5, 2)[0].tolist() == [False, True, True, True, True, False]


def test_naming_counts_caught_attacks_only() -> None:
    rows = [_row(caught=True, named="A"), _row(caught=True, named="B"), _row(caught=False, named=None)]
    result = naming(rows, [["A", "C"], ["C"], ["B"]])
    assert (result.caught, result.correct) == (2, 1)
    assert (result.most_common_loop, result.most_common_correct) == ("C", 2)


def test_naming_refuses_a_list_of_another_length() -> None:
    with pytest.raises(ValueError, match="1 attacks in the labels, 2"):
        naming([_row(caught=True, named="A")], [["A"], ["B"]])


CHECKS = {
    "lags_s": [0, 1, 2, 5],
    "ridge": 1e-6,
    "fit_stride": 1,
    "smooth_s": 3,
    "checks": [
        {"name": t, "loop": f"loop {t}", "target": t, "inputs": [i], "change_s": 0, "meaning": "m"}
        for t, i in (("P1_A", "P1_B"), ("P1_B", "P1_A"), ("P1_C", "P1_B"))
    ],
}


@pytest.fixture
def plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ChecksPlan:
    root = synthetic.build(tmp_path / "data")
    pca = synthetic.configs(root, tmp_path / "configs", ("pca",))
    checks = tmp_path / "checks.yaml"
    checks.write_text(yaml.safe_dump(CHECKS))
    loops = tmp_path / "loops.yaml"
    loops.write_text(yaml.safe_dump({"other": [["x"]]}))
    results = tmp_path / "results"
    results.mkdir()

    def committed(paths: list[Path]) -> None:
        assert plan_files <= set(paths)

    plan_files = {checks, tmp_path / "toy-frozen.json", pca["pca"]}
    monkeypatch.setattr(checks_module, "check_committed", committed)
    monkeypatch.setattr(
        "grid_evals.pipeline.git_state", lambda: {"git_sha": "0" * 40, "git_dirty": False, "git_branch": "x"}
    )
    release = {
        "version": "21.03",
        "root": root,
        "train": ["train1", "train2"],
        "pca": pca["pca"],
    }
    return ChecksPlan.model_validate(
        {
            "name": "toy",
            "checks": checks,
            "develop": [{**release, "test": synthetic.VALIDATION}],
            "exam": {**release, "test": synthetic.HELDOUT},
            "lines": [1.0, 1.5, 3.0],
            "holds_s": [0, 15],
            "max_false_alarms_per_day": 50.0,
            "pca_frozen": Path("evals/frozen/hai-21.03.json"),
            "frozen": tmp_path / "toy-frozen.json",
            "attack_loops": loops,
            "goals": {"caught": 2, "false_alarms_per_day": 1000.0, "beats_pca": False},
            "results_dir": results,
            "bootstrap_resamples": 1000,
        }
    )


def test_develop_then_exam_once(plan: ChecksPlan, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    develop = run_checks_develop(plan, tmp_path / "runs")
    frozen = ChecksFrozen.model_validate_json(plan.frozen.read_text())
    assert frozen.source_run_id == develop.name
    assert frozen.line in plan.lines

    rehearsal = run_checks_exam(plan, tmp_path / "runs", rehearse=True)
    assert "rehearsal" in rehearsal.name
    lock = plan.results_dir / "toy-21.03-checks.lock"
    assert not lock.exists()
    assert not (plan.results_dir / "toy.json").exists()

    # The lock must be on disk before any exam label is read.
    real = checks_module.with_labels

    def guarded(scored: checks_module.Scored) -> checks_module.Scored:
        assert lock.exists()
        return real(scored)

    monkeypatch.setattr(checks_module, "with_labels", guarded)
    out = run_checks_exam(plan, tmp_path / "runs", rehearse=False)
    report = json.loads((out / "report.json").read_text())
    assert report["result"]["naming"] is None
    assert len(report["result"]["events"]) == 3
    saved = np.load(out / "alarms.npz")
    assert saved["checks_0"].shape == saved["pca_0"].shape == (1400,)
    assert report["goals"]["caught at least 2"]
    share = report["result"]["checks"]["normal_time_in_alarm"]
    assert f"| {share:.1%} |" in (out / "report.md").read_text()
    with pytest.raises(RuntimeError, match="spent"):
        run_checks_exam(plan, tmp_path / "runs", rehearse=False)

    named = [e["named"] for e in report["result"]["events"]]
    plan.attack_loops.write_text(yaml.safe_dump({"21.03": [[n or "x"] for n in named]}))
    result = run_checks_naming(plan)
    assert result.correct == result.caught == report["result"]["checks"]["events_caught"]


@pytest.fixture
def no_data(monkeypatch: pytest.MonkeyPatch) -> None:
    """Any attempt to read a release ends the run."""

    def stop(*_: object, **__: object) -> None:
        raise StopRunError

    for name in ("score_release", "fit_checks", "load_split"):
        monkeypatch.setattr(checks_module, name, stop)


def _freeze(plan: ChecksPlan) -> None:
    sha = checks_module.file_sha256(plan.checks)
    frozen = ChecksFrozen(source_run_id="r", git_sha="s", checks_sha256=sha, line=1.5, hold_s=15)
    plan.frozen.write_text(frozen.model_dump_json())


@pytest.mark.usefixtures("no_data")
def test_labels_read_under_any_plan_name_spend_the_release(plan: ChecksPlan, tmp_path: Path) -> None:
    _freeze(plan)
    lock = plan.results_dir / "another-plan-21.03-0123456789ab.lock"
    lock.write_text("{}\n")
    with pytest.raises(RuntimeError, match="spent"):
        run_checks_exam(plan, tmp_path / "runs", rehearse=False)
    with pytest.raises(StopRunError):
        run_checks_exam(plan, tmp_path / "rehearsal", rehearse=True)
    lock.rename(plan.results_dir / "another-plan-22.04-0123456789ab.lock")
    with pytest.raises(StopRunError):
        run_checks_exam(plan, tmp_path / "runs", rehearse=False)


@pytest.mark.usefixtures("plan", "no_data")
@pytest.mark.parametrize("name", ["hai-checks", "another-name"])
@pytest.mark.parametrize(("version", "spent"), [("22.04", True), ("23.05", True), ("20.07", False)])
def test_the_committed_plan_against_the_committed_locks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, version: str, spent: bool
) -> None:
    monkeypatch.setattr(checks_module, "check_committed", synthetic.all_committed)
    raw = yaml.safe_load(resolve(Path("evals/configs/hai-checks.yaml")).read_text())
    raw["name"], raw["exam"]["version"] = name, version
    with pytest.raises(RuntimeError if spent else StopRunError, match="spent" if spent else None):
        run_checks_exam(ChecksPlan.model_validate(raw), tmp_path / "runs", rehearse=False)


@pytest.mark.parametrize("dirty", [True, None])  # None: git could not be read
@pytest.mark.usefixtures("no_data")
def test_the_exam_refuses_a_dirty_or_unknown_tree(
    plan: ChecksPlan, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dirty: bool | None
) -> None:
    _freeze(plan)
    monkeypatch.setattr(pipeline, "git_state", lambda: {"git_sha": "s", "git_dirty": dirty})
    with pytest.raises(RuntimeError, match="commit first"):
        run_checks_exam(plan, tmp_path / "runs", rehearse=False)


@pytest.mark.usefixtures("no_data")
def test_only_the_exam_touches_the_test_files_of_a_release_waiting_for_it(
    plan: ChecksPlan, tmp_path: Path
) -> None:
    _freeze(plan)
    waiting = plan.exam.model_copy(update={"version": "20.07"})
    develop = plan.model_copy(update={"develop": [plan.develop[0], waiting]})
    with pytest.raises(ValueError, match="one-shot exam"):
        run_checks_develop(develop, tmp_path / "runs")
    rehearse = plan.model_copy(update={"develop": [waiting]})
    with pytest.raises(ValueError, match="one-shot exam"):
        run_checks_exam(rehearse, tmp_path / "runs", rehearse=True)
    assert not (tmp_path / "runs").exists()

    export = plan.model_copy(update={"exam": waiting})
    with pytest.raises(ValueError, match="one-shot exam"):
        export_checks(export, "20.07", tmp_path / "a.json", "test1", None)
    with pytest.raises(StopRunError):  # without a reference it reads the training files only
        export_checks(export, "20.07", tmp_path / "a.json", None, None)


def test_exam_refuses_checks_changed_after_freezing(plan: ChecksPlan, tmp_path: Path) -> None:
    run_checks_develop(plan, tmp_path / "runs")
    plan.checks.write_text(plan.checks.read_text() + "\n# edited\n")
    with pytest.raises(RuntimeError, match="changed after"):
        run_checks_exam(plan, tmp_path / "runs", rehearse=True)


def test_a_rename_that_matches_nothing_is_refused(plan: ChecksPlan, tmp_path: Path) -> None:
    release = plan.develop[0].model_copy(update={"renames": {"NOT_A_TAG": "P1_A"}})
    with pytest.raises(ValueError, match="NOT_A_TAG"):
        run_checks_develop(plan.model_copy(update={"develop": [release]}), tmp_path / "runs")


def test_a_missing_tag_the_plan_does_not_name_is_refused(plan: ChecksPlan, tmp_path: Path) -> None:
    release = plan.develop[0].model_copy(update={"absent": ["P1_A"]})
    with pytest.raises(ValueError, match="the plan says"):
        run_checks_develop(plan.model_copy(update={"develop": [release]}), tmp_path / "runs")


def test_the_exported_checks_are_the_ones_the_line_was_chosen_for(plan: ChecksPlan, tmp_path: Path) -> None:
    run_checks_develop(plan, tmp_path / "runs")
    out, config = tmp_path / "a.json", tmp_path / "alerts.json"
    sha = export_checks(plan, "21.03", out, "test1", config)
    artifact, service = json.loads(out.read_text()), json.loads(config.read_text())
    frozen = ChecksFrozen.model_validate_json(plan.frozen.read_text())
    assert artifact["provenance"]["checks_sha256"] == frozen.checks_sha256
    assert service["artifact"]["sha256"] == sha
    assert (tmp_path / "a.test1_reference.csv").read_text().startswith("timestamp_ms,score,alarm_frozen\n")

    plan.checks.write_text(yaml.safe_dump({**CHECKS, "smooth_s": 4}))
    with pytest.raises(RuntimeError, match="changed after"):
        export_checks(plan, "21.03", out, None, None)
