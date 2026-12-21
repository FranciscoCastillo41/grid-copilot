"""ADR 0016: localisation scoring and the graph detector's validation run on synthetic data."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest
import synthetic

import grid_evals.pipeline as pipeline_module
from grid_evals.events import Track
from grid_evals.fusion import Single
from grid_evals.graph import GraphPlan, localisation, run_graph_validation
from grid_evals.plan import Frozen, resolve

T = datetime(2026, 1, 1, tzinfo=UTC)


def test_localisation_hand_case() -> None:
    """Three events: P1 (named P1: right), P2 (named P2: right), P1 (missed). Chance names P1: 1 of 2."""
    n = 30
    labels = np.zeros(n, dtype=np.int64)
    p1 = np.zeros(n, dtype=np.int64)
    p2 = np.zeros(n, dtype=np.int64)
    labels[2:6] = p1[2:6] = 1
    labels[10:15] = p2[10:15] = 1
    labels[20:25] = p1[20:25] = 1
    t = Track("t", np.arange(n, dtype=np.int64) * 1000, {}, labels, {"P1": p1, "P2": p2})
    mask = np.zeros(n, dtype=np.bool_)
    mask[3:5] = mask[12:16] = True
    top = np.zeros(n, dtype=np.int64)  # always P1
    top[12] = 1  # ...except at the second event's first alarm second, where it names P2
    x = localisation([t], [mask], [top])
    assert (x.caught_events, x.correct, x.chance_process, x.chance_correct) == (2, 2, "P1", 1)
    top[12] = 3  # a process beyond P1-P3 (P4 or other) is never right
    assert localisation([t], [mask], [top]).correct == 1


def _plan(root: Path, cfg: dict[str, Path], reference: Path) -> GraphPlan:
    return GraphPlan.model_validate(
        {
            "name": "smoke-graph",
            "dataset_version": "21.03",
            "data_root": str(root),
            "detectors": {k: str(v) for k, v in cfg.items()},
            "candidate": "graph",
            "reference_frozen": str(reference),
            "validation_splits": synthetic.VALIDATION,
            "heldout_splits": synthetic.HELDOUT,
            "grid": synthetic.small_grid(),
            "bootstrap_resamples": 1000,
            "protocol": "ADR 0016",
            "heldout_label": "heldout (third look)",
        }
    )


@pytest.fixture(scope="module")
def setup(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict[str, Path], Path]:
    base = tmp_path_factory.mktemp("graph")
    root = synthetic.build(base / "hai")
    cfg = synthetic.configs(root, base / "configs", kinds=("pca", "graph"))
    reference = base / "reference.json"
    reference.write_text(resolve(Path("evals/frozen/hai-21.03.json")).read_text())
    return root, cfg, reference


def test_graph_run_freezes_its_line_and_keeps_pca_verbatim(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, setup: tuple[Path, dict[str, Path], Path]
) -> None:
    root, cfg, reference = setup
    runs = tmp_path / "runs"
    events: list[str] = []
    real = pipeline_module.read_labels

    def recording(data_root: Path, version: str, tracks: list[Track]) -> list[Track]:
        frozen = any(runs.glob("*/frozen_params.json"))
        events.append(f"{','.join(sorted({t.split for t in tracks}))}:{'frozen' if frozen else 'open'}")
        return real(data_root, version, tracks)

    monkeypatch.setattr("grid_evals.layered.read_labels", recording)
    out = run_graph_validation(_plan(root, cfg, reference), runs, started=T)
    assert events == ["test2,test4:open", "test1,test3:frozen"]

    frozen = Frozen.model_validate_json((out / "frozen.json").read_text())
    ref = Frozen.model_validate_json(reference.read_text())
    assert set(frozen.choices) == {"pca", "graph"}
    assert frozen.choices["pca"] == ref.choices["pca"]
    assert isinstance(frozen.choices["graph"].rule, Single)
    assert frozen.protocol == "ADR 0016"
    report = json.loads((out / "report.json").read_text())
    assert set(report["comparisons"]["heldout (third look)"]) == {"graph"}
    loc = report["localisation"]["graph"]
    assert set(loc) == {"validation", "heldout (third look)"}
    assert all(x["correct"] <= x["caught_events"] for x in loc.values())
    assert "Localisation of graph" in (out / "report.md").read_text()


def test_graph_run_needs_both_detectors(tmp_path: Path, setup: tuple[Path, dict[str, Path], Path]) -> None:
    root, cfg, reference = setup
    plan = _plan(root, {"pca": cfg["pca"]}, reference)
    with pytest.raises(ValueError, match="graph"):
        run_graph_validation(plan, tmp_path / "runs", started=T)


def test_committed_20_07_exam_plan_matches_the_committed_frozen_file() -> None:
    """The exam refuses a hash mismatch at run time; catch it here first, before anyone fetches data."""
    from grid_evals.pipeline import check_same_hyperparameters
    from grid_evals.plan import ExamPlan, load_plan

    plan = load_plan(resolve(Path("evals/configs/hai-20.07-graph-exam.yaml")), ExamPlan)
    frozen = Frozen.model_validate_json(resolve(plan.frozen).read_text())
    assert frozen.params_sha256() == plan.expected_params_sha256
    assert frozen.protocol == "ADR 0016"
    assert frozen.champion == "pca"
    check_same_hyperparameters(plan.detectors, plan.reference_detectors)
    assert not plan.post_exam
    for path in plan.detectors.values():
        assert "hai-20.07" in str(path)
