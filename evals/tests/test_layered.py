"""ADR 0013: the k-of-n vote, its continuous score, the paired bootstrap, and the layered validation run."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest
import synthetic
from hypothesis import given, settings
from hypothesis import strategies as st

import grid_evals.pipeline as pipeline_module
from grid_evals.events import Track
from grid_evals.fusion import Anchors, Layered, LayeredGated, Single, alarm, layered_score
from grid_evals.layered import LAYERED, LAYERED_GATED, LayeredPlan, run_layered_validation
from grid_evals.metrics import paired
from grid_evals.pipeline import run_exam
from grid_evals.plan import ExamPlan, Frozen, resolve

T = datetime(2026, 1, 1, tzinfo=UTC)
LAYERS = ["pca", "subsystem", "physics", "drift"]


@pytest.fixture(autouse=True)
def clean_tree(monkeypatch: pytest.MonkeyPatch) -> None:
    """An exam refuses a dirty tree, and the tree is dirty while someone edits this file."""
    monkeypatch.setattr(pipeline_module, "git_state", lambda: {"git_sha": "0" * 40, "git_dirty": False})
    monkeypatch.setattr(pipeline_module, "check_committed", synthetic.all_committed)


def _track(labels: list[int], **scores: Sequence[float]) -> Track:
    n = len(labels)
    return Track(
        "t",
        np.arange(n, dtype=np.int64) * 1000,
        {k: np.array(v, dtype=np.float64) for k, v in scores.items()},
        np.array(labels, dtype=np.int64),
    )


def _anchors(**th: float) -> Anchors:
    return Anchors(threshold=th, log_mean=dict.fromkeys(th, 0.0), log_std=dict.fromkeys(th, 1.0))


def test_vote_hand_cases() -> None:
    a = [0, 3, 3, 0, 0, 0, 0, 0]
    b = [0, 0, 0, 0, 5, 0, 0, 0]  # line 2 x 2 = 4
    c = [0, 0, 3, 0, 0, 0, 0, 9]
    t = _track([0] * 8, a=a, b=b, c=c)
    anchors = _anchors(a=1.0, b=2.0, c=1.0)
    rule = Layered(layers=["a", "b", "c"], m=1, window=0, k=2.0)
    np.testing.assert_array_equal(alarm(rule, t, anchors), [0, 1, 1, 0, 1, 0, 0, 1])
    two = rule.model_copy(update={"m": 2})
    np.testing.assert_array_equal(alarm(two, t, anchors), [0, 0, 1, 0, 0, 0, 0, 0])
    # Held 2 s: a fires at 1-2 (held to 4), c at 2 (held to 4), b at 4 (held to 6), c at 7.
    held = rule.model_copy(update={"m": 2, "window": 2})
    np.testing.assert_array_equal(alarm(held, t, anchors), [0, 0, 1, 1, 1, 0, 0, 0])
    # Held 3 s: a held 1-5, c held 2-5 and from 7, b held 4-7: all three at 4 and 5.
    three = rule.model_copy(update={"m": 3, "window": 3})
    np.testing.assert_array_equal(alarm(three, t, anchors), [0, 0, 0, 0, 1, 1, 0, 0])


@settings(max_examples=50, deadline=None)
@given(data=st.data(), m=st.integers(min_value=1, max_value=3), k=st.floats(min_value=0.3, max_value=5.0))
def test_layered_score_matches_the_vote_without_hold(data: st.DataObject, m: int, k: float) -> None:
    n = 30
    floats = st.lists(
        st.one_of(st.just(float("nan")), st.floats(min_value=0, max_value=10)), min_size=n, max_size=n
    )
    t = _track([0] * n, a=data.draw(floats), b=data.draw(floats), c=data.draw(floats))
    anchors = _anchors(a=1.0, b=2.0, c=0.5)
    rule = Layered(layers=["a", "b", "c"], m=m, window=0, k=k)
    s = layered_score(t, ["a", "b", "c"], m, anchors)
    np.testing.assert_array_equal(np.nan_to_num(s, nan=-np.inf) > k, alarm(rule, t, anchors))


def test_paired_bootstrap_of_identical_rules_is_zero_and_says_so() -> None:
    labels = [0] * 20 + [1] * 5 + [0] * 20 + [1] * 5 + [0] * 20
    score = [0.0] * 70
    score[22] = score[60] = 9.0
    t = _track(labels, a=score)
    a = [alarm(Single(detector="a", k=1.0), t, _anchors(a=1.0))]
    p = paired([t], a, a, resamples=1000)
    assert p.etapr_f1.value == 0.0
    assert p.etapr_f1.lo == 0.0
    assert p.etapr_f1.hi == 0.0
    assert p.events_caught == 0
    assert p.verdict() == "no clear difference"


def test_paired_bootstrap_sees_a_clear_win() -> None:
    labels = ([0] * 30 + [1] * 10) * 12 + [0] * 30
    t = _track(labels, a=[1.0 if x else 0.0 for x in labels], b=[0.0] * len(labels))
    anchors = _anchors(a=0.5, b=0.5)
    good = [alarm(Single(detector="a", k=1.0), t, anchors)]
    none = [alarm(Single(detector="b", k=1.0), t, anchors)]
    p = paired([t], good, none, resamples=1000)
    assert p.events_caught == 12
    assert p.etapr_f1.lo is not None
    assert p.etapr_f1.lo > 0
    assert p.verdict() == "higher eTaPR F1"


# --- the validation run -----------------------------------------------------------------------------------


def _committed_like_reference(tmp: Path) -> Path:
    """A frozen file shaped like evals/frozen/hai-21.03.json, with PCA as champion."""
    raw = json.loads(resolve(Path("evals/frozen/hai-21.03.json")).read_text())
    path = tmp / "reference.json"
    path.write_text(json.dumps(raw))
    return path


def _plan(root: Path, cfg: dict[str, Path], reference: Path) -> LayeredPlan:
    return LayeredPlan.model_validate(
        {
            "name": "smoke-layered",
            "dataset_version": "21.03",
            "data_root": str(root),
            "detectors": {k: str(v) for k, v in cfg.items()},
            "layers": LAYERS,
            "diagnostics": ["subsystem", "physics", "drift"],
            "reference_frozen": str(reference),
            "validation_splits": synthetic.VALIDATION,
            "heldout_splits": synthetic.HELDOUT,
            "grid": {**synthetic.small_grid(), "votes": [1, 2]},
            "bootstrap_resamples": 1000,
        }
    )


@pytest.fixture(scope="module")
def layered_run(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path, dict[str, Path], Path]:
    base = tmp_path_factory.mktemp("layered")
    root = synthetic.build(base / "hai")
    cfg = synthetic.configs(root, base / "configs", kinds=tuple(LAYERS))
    reference = _committed_like_reference(base)
    return run_layered_validation(_plan(root, cfg, reference), base / "runs", started=T), root, cfg, reference


def test_layered_run_freezes_the_vote_and_keeps_the_pca_champion_verbatim(
    layered_run: tuple[Path, Path, dict[str, Path], Path],
) -> None:
    out, _, _, reference = layered_run
    frozen = Frozen.model_validate_json((out / "frozen.json").read_text())
    ref = Frozen.model_validate_json(reference.read_text())
    assert set(frozen.choices) == {"pca", "subsystem", "physics", "drift", LAYERED}
    assert frozen.choices["pca"] == ref.choices["pca"]
    rule = frozen.choices[LAYERED].rule
    assert isinstance(rule, Layered)
    assert rule.layers == LAYERS
    assert frozen.protocol == "ADR 0013"
    report = json.loads((out / "report.json").read_text())
    assert set(report["comparisons"]["heldout"]) == {"subsystem", "physics", "drift", LAYERED}
    assert report["params_sha256"] == frozen.params_sha256()
    assert "Paired against the PCA reference" in (out / "report.md").read_text()


@pytest.mark.parametrize("gated", [False, True])
def test_layered_reads_heldout_labels_only_after_freezing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    layered_run: tuple[Path, Path, dict[str, Path], Path],
    gated: bool,
) -> None:
    _, root, cfg, reference = layered_run
    runs = tmp_path / "runs"
    events: list[str] = []
    real = pipeline_module.read_labels

    def recording(data_root: Path, version: str, tracks: list[Track]) -> list[Track]:
        frozen = any(runs.glob("*/frozen_params.json"))
        events.append(f"{','.join(sorted({t.split for t in tracks}))}:{'frozen' if frozen else 'open'}")
        return real(data_root, version, tracks)

    monkeypatch.setattr("grid_evals.layered.read_labels", recording)
    plan = _plan(root, cfg, reference)
    if gated:
        plan = plan.model_copy(update={"gated": True, "protocol": "ADR 0015", "heldout_label": "second look"})
    run_layered_validation(plan, runs, started=T)
    assert events == ["test2,test4:open", "test1,test3:frozen"]


def test_layered_refuses_a_reference_that_is_not_pca(tmp_path: Path) -> None:
    raw = json.loads(resolve(Path("evals/frozen/hai-21.03.json")).read_text())
    raw["champion"] = "cascade"
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(raw))
    plan = _plan(tmp_path, {k: tmp_path / f"{k}.yaml" for k in LAYERS}, bad)
    with pytest.raises(ValueError, match="champion is cascade"):
        run_layered_validation(plan, tmp_path / "runs", started=T)


def test_layered_refuses_a_release_waiting_for_its_exam(tmp_path: Path) -> None:
    plan = _plan(tmp_path, {k: tmp_path / f"{k}.yaml" for k in LAYERS}, tmp_path / "none.json")
    with pytest.raises(ValueError, match="one-shot exam"):
        run_layered_validation(
            plan.model_copy(update={"dataset_version": "20.07"}), tmp_path / "runs", started=T
        )


def test_post_exam_run_is_labelled_and_compared(
    tmp_path: Path, layered_run: tuple[Path, Path, dict[str, Path], Path]
) -> None:
    out, root, cfg, _ = layered_run
    frozen = Frozen.model_validate_json((out / "frozen.json").read_text())
    plan = ExamPlan.model_validate(
        {
            "name": "post-exam",
            "dataset_version": "21.03",
            "data_root": str(root),
            "detectors": {k: str(v) for k, v in cfg.items()},
            "exam_splits": synthetic.HELDOUT,
            "frozen": str(out / "frozen.json"),
            "expected_params_sha256": frozen.params_sha256(),
            "reference_detectors": {k: str(v) for k, v in cfg.items()},
            "results_dir": str(tmp_path / "results"),
            "bootstrap_resamples": 1000,
            "post_exam": True,
            "notice": "Post-exam: not a clean test.",
        }
    )
    run = run_exam(plan, tmp_path / "exam", started=T)
    report = json.loads((run / "report.json").read_text())
    assert report["kind"].startswith("post-exam")
    assert LAYERED in report["comparisons"]["exam"]
    assert "> **Post-exam: not a clean test.**" in (run / "report.md").read_text()
    with pytest.raises(RuntimeError, match="spent"):
        run_exam(plan, tmp_path / "exam", started=T)


def test_label_column_is_found_in_any_case(tmp_path: Path) -> None:
    """HAI 22.04 calls the overall label `Attack`."""
    from model_conftest import build_test_columns, write_split  # pyright: ignore[reportMissingImports]

    cols, label = build_test_columns(0, 50, 1, [(10, 20, "P1_A", 5.0)], noise=0.01)
    write_split(
        tmp_path, "test1", synthetic.T0_MS + 1000 * np.arange(50, dtype=np.int64), cols, {"Attack": label}
    )
    t = Track("test1", synthetic.T0_MS + 1000 * np.arange(50, dtype=np.int64), {"x": np.zeros(50)})
    [labelled] = pipeline_module.read_labels(tmp_path, "21.03", [t])
    assert labelled.labels is not None
    assert int(labelled.labels.sum()) == 10


@pytest.mark.parametrize("plan_file", ["hai-22.04-layered-exam.yaml", "hai-23.05-layered-post-exam.yaml"])
def test_committed_exam_plans_match_the_committed_frozen_file(plan_file: str) -> None:
    """The exam refuses a hash mismatch at run time; catch it here first, before anyone fetches data."""
    from grid_evals.pipeline import check_same_hyperparameters
    from grid_evals.plan import load_plan

    plan = load_plan(resolve(Path("evals/configs") / plan_file), ExamPlan)
    frozen = Frozen.model_validate_json(resolve(plan.frozen).read_text())
    assert frozen.params_sha256() == plan.expected_params_sha256
    assert frozen.protocol == "ADR 0015"
    assert set(plan.detectors) == set(plan.reference_detectors)
    check_same_hyperparameters(plan.detectors, plan.reference_detectors)
    assert plan.post_exam == plan_file.startswith("hai-23.05")
    for path in plan.detectors.values():
        assert plan.dataset_version in str(path)


# --- ADR 0015: evidence-gated vote -------------------------------------------------------------------


def test_gated_vote_ends_with_the_last_firing_layer() -> None:
    a = [0, 3, 3, 0, 0, 0, 0, 0]
    b = [0, 0, 0, 0, 5, 0, 0, 0]
    c = [0, 0, 3, 0, 0, 0, 0, 9]
    t = _track([0] * 8, a=a, b=b, c=c)
    anchors = _anchors(a=1.0, b=2.0, c=1.0)
    held = Layered(layers=["a", "b", "c"], m=2, window=2, k=2.0)
    gated = LayeredGated(layers=["a", "b", "c"], m=2, window=2, k=2.0)
    np.testing.assert_array_equal(alarm(held, t, anchors), [0, 0, 1, 1, 1, 0, 0, 0])
    # Second 3: a and c are still held, but nobody fires now, so the gated alarm is off.
    np.testing.assert_array_equal(alarm(gated, t, anchors), [0, 0, 1, 0, 1, 0, 0, 0])
    # m = 1, held 3 s: the held vote runs to second 5 after b fires at 4; the gated one stops at 4.
    one = Layered(layers=["a", "b", "c"], m=1, window=3, k=2.0)
    one_gated = LayeredGated(layers=["a", "b", "c"], m=1, window=3, k=2.0)
    np.testing.assert_array_equal(alarm(one, t, anchors), [0, 1, 1, 1, 1, 1, 1, 1])
    np.testing.assert_array_equal(alarm(one_gated, t, anchors), [0, 1, 1, 0, 1, 0, 0, 1])


@settings(max_examples=50, deadline=None)
@given(
    data=st.data(),
    m=st.integers(min_value=1, max_value=3),
    window=st.integers(min_value=0, max_value=6),
    cut=st.integers(min_value=1, max_value=29),
)
def test_gated_vote_is_a_causal_subset_of_the_held_vote(
    data: st.DataObject, m: int, window: int, cut: int
) -> None:
    n = 30
    floats = st.lists(
        st.one_of(st.just(float("nan")), st.floats(min_value=0, max_value=10)), min_size=n, max_size=n
    )
    scores = {name: data.draw(floats) for name in ("a", "b", "c")}
    anchors = _anchors(a=1.0, b=2.0, c=0.5)
    gated = LayeredGated(layers=["a", "b", "c"], m=m, window=window, k=1.5)
    held = Layered(layers=["a", "b", "c"], m=m, window=window, k=1.5)
    t = _track([0] * n, **scores)
    g = alarm(gated, t, anchors)
    assert not np.any(g & ~alarm(held, t, anchors))
    future = {k: v[:cut] + [9.0] * (n - cut) for k, v in scores.items()}
    np.testing.assert_array_equal(alarm(gated, _track([0] * n, **future), anchors)[:cut], g[:cut])


def test_gated_run_declares_the_better_vote_and_labels_the_second_look(
    tmp_path: Path, layered_run: tuple[Path, Path, dict[str, Path], Path]
) -> None:
    _, root, cfg, reference = layered_run
    raw = _plan(root, cfg, reference).model_dump(mode="json")
    plan = LayeredPlan.model_validate(
        {**raw, "gated": True, "protocol": "ADR 0015", "heldout_label": "heldout (second look)"}
    )
    out = run_layered_validation(plan, tmp_path / "runs", started=T)
    frozen = Frozen.model_validate_json((out / "frozen.json").read_text())
    assert set(frozen.choices) == {"pca", "subsystem", "physics", "drift", LAYERED, LAYERED_GATED}
    assert isinstance(frozen.choices[LAYERED_GATED].rule, LayeredGated)
    assert frozen.best_fusion in (LAYERED, LAYERED_GATED)
    assert frozen.protocol == "ADR 0015"
    report = json.loads((out / "report.json").read_text())
    assert set(report["piles"]) == {"validation", "heldout (second look)"}
    assert report["declared_vote"] == frozen.best_fusion
    assert "## Heldout (second look) pile" in (out / "report.md").read_text()
