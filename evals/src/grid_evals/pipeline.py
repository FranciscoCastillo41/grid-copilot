"""The two Phase 3 runs (ADR 0009).

`run_validation`: fit every detector on train data, score the labelled validation files, choose every rule's
parameters there, write `frozen_params.json`, and only then read held-out labels, score, and pick the
champion.

`run_exam`: retrain on a new dataset version, recompute the label-free anchors on its train tail, apply the
frozen parameters, write a lock, and only then read exam labels and report. Refuses a second run on the same
labels, under any plan name.
"""

from __future__ import annotations

import hashlib
import json
import logging
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
from grid_model.config import load_config
from grid_model.data import load_split, refuse_unread_release
from grid_model.train import FittedPipeline, GitState, fit_pipeline, git_state
from sensor_frame import open_split

from grid_evals import calibrate as cal
from grid_evals.drift import noise_sensitivity
from grid_evals.events import PROCESSES, IntArray, Track
from grid_evals.fusion import (
    CONFIRM,
    TRIPWIRE,
    Anchors,
    Blend,
    Rule,
    Single,
    alarm,
    blend_anchor,
    compute_anchors,
    rule_score,
)
from grid_evals.metrics import Summary, ci_overlap, paired, summarise
from grid_evals.plan import ExamPlan, Frozen, RecalPlan, ValidationPlan, file_sha256, resolve
from grid_evals.report import render_markdown

log = logging.getLogger(__name__)

SINGLES = ("pca", "cnn", "zscore", "iforest")
FUSIONS = ("cascade", "and", "blend")


@dataclass(frozen=True)
class Run:
    """One eval run: its id, its new output folder, and the code state read once at the start."""

    run_id: str
    out: Path
    started: datetime
    git: GitState

    @classmethod
    def start(cls, name: str, out_root: Path, started: datetime | None) -> Run:
        started = started or datetime.now(UTC)
        git = git_state()
        run_id = stamp(name, started)
        out = out_root / run_id
        out.mkdir(parents=True, exist_ok=False)
        return cls(run_id, out, started, git)

    def provenance(self, plan: ValidationPlan | ExamPlan | RecalPlan) -> dict[str, object]:
        """The report fields that trace a result to its code, data and plan."""
        return {
            "started_at": self.started.isoformat(),
            **self.git,
            "dataset_version": plan.dataset_version,
            "plan": plan.model_dump(mode="json"),
        }


@dataclass(frozen=True)
class Fitted:
    pipelines: dict[str, FittedPipeline]
    tail: list[Track]
    anchors: Anchors


def fit_all(detectors: dict[str, Path], data_root: Path, dataset_version: str) -> Fitted:
    """Fit every detector on train data only and build the attack-free train-tail tracks."""
    pipelines: dict[str, FittedPipeline] = {}
    for name, path in detectors.items():
        config = load_config(resolve(path))
        if resolve(config.data.root) != resolve(data_root) or config.dataset_version != dataset_version:
            raise ValueError(f"{name}: config {path} reads {config.data.root} {config.dataset_version}")
        log.info("fitting %s", name)
        pipelines[name] = fit_pipeline(config)
    first = next(iter(pipelines.values()))
    tail: list[Track] = []
    for i, seg in enumerate(first.val_segments):
        for name, p in pipelines.items():
            if not np.array_equal(p.val_segments[i].timestamps, seg.timestamps):
                raise ValueError(
                    f"{name}: train tail differs from other detectors; configs must share the split"
                )
        tail.append(Track(seg.split, seg.timestamps, {n: p.val_scores[i] for n, p in pipelines.items()}))
    anchors = compute_anchors(tail, {n: p.threshold for n, p in pipelines.items()})
    return Fitted(pipelines, tail, anchors)


def score_splits(fitted: Fitted, data_root: Path, dataset_version: str, splits: list[str]) -> list[Track]:
    """Score labelled splits **without reading their labels**."""
    tracks: list[Track] = []
    for split in splits:
        s = load_split(resolve(data_root), split, dataset_version, labels=False)
        for p in fitted.pipelines.values():
            p.check_tags(s)
        for seg in s.segments:
            tracks.append(
                Track(split, seg.timestamps, {n: p.score(seg) for n, p in fitted.pipelines.items()})
            )
    return tracks


def read_labels(data_root: Path, dataset_version: str, tracks: list[Track]) -> list[Track]:
    """Attach the overall label and per-process labels (where the split has them) to scored tracks."""
    out: list[Track] = []
    cache: dict[str, tuple[IntArray, IntArray, dict[str, IntArray]]] = {}
    for t in tracks:
        if t.split not in cache:
            frame = open_split(resolve(data_root) / t.split, dataset_version)
            labels = frame.labels()
            overall = next((c for c in labels.columns if c.lower() in ("attack", "label")), None)
            if overall is None:
                raise ValueError(f"{t.split}: no attack/label column")
            columns = [overall, *(f"attack_{p}" for p in PROCESSES if f"attack_{p}" in labels.columns)]
            nulls = {c: labels[c].null_count() for c in columns if labels[c].null_count()}
            if nulls:
                raise ValueError(f"{t.split}: null labels {nulls}; refusing to read them as normal")
            ts = labels["timestamp"].cast(pl.Int64).to_numpy()
            procs = {
                p: labels[f"attack_{p}"].to_numpy().astype(np.int64)
                for p in PROCESSES
                if f"attack_{p}" in labels.columns
            }
            cache[t.split] = (ts, labels[overall].to_numpy().astype(np.int64), procs)
        ts, overall_values, procs = cache[t.split]
        idx = np.searchsorted(ts, t.timestamps)
        if not np.array_equal(ts[np.minimum(idx, ts.size - 1)], t.timestamps):
            raise ValueError(f"{t.split}: label timestamps do not cover the scored seconds")
        out.append(t.with_labels(overall_values[idx], {p: v[idx] for p, v in procs.items()}))
    return out


def _blend_lines(choices: dict[str, cal.Choice], fitted: Fitted) -> dict[str, float | None]:
    """Blend anchors are recomputed on the train tail of the data being scored (label-free)."""
    out: dict[str, float | None] = {}
    for name, c in choices.items():
        out[name] = blend_anchor(fitted.tail, c.rule.w, fitted.anchors) if isinstance(c.rule, Blend) else None
    return out


def summarise_all(
    choices: dict[str, cal.Choice], tracks: list[Track], fitted: Fitted, resamples: int
) -> dict[str, Summary]:
    lines = _blend_lines(choices, fitted)
    out: dict[str, Summary] = {}
    for name, c in choices.items():
        rule: Rule = c.rule
        alarms = [alarm(rule, t, fitted.anchors, lines[name]) for t in tracks]
        scores = [rule_score(rule, t, fitted.anchors) for t in tracks]
        score = None if any(s is None for s in scores) else [s for s in scores if s is not None]
        out[name] = summarise(tracks, alarms, score, resamples=resamples)
    return out


def compare_to_reference(
    choices: dict[str, cal.Choice], tracks: list[Track], fitted: Fitted, resamples: int
) -> dict[str, dict[str, object]]:
    """Paired bootstrap of every candidate against the PCA reference (`pca`), if the choices have one."""
    if TRIPWIRE not in choices:
        return {}
    lines = _blend_lines(choices, fitted)
    ref = [alarm(choices[TRIPWIRE].rule, t, fitted.anchors) for t in tracks]
    out: dict[str, dict[str, object]] = {}
    for name, c in choices.items():
        if name == TRIPWIRE:
            continue
        p = paired(tracks, [alarm(c.rule, t, fitted.anchors, lines[name]) for t in tracks], ref, resamples)
        out[name] = {**p.model_dump(), "verdict": p.verdict()}
    return out


def champion(summaries: dict[str, Summary], fusion: str) -> tuple[str, str]:
    """ADR 0007: the fusion replaces PCA only if its eTaPR F1 CI is clear of PCA's (and higher), or the CIs
    overlap and it has fewer false alarms/day."""
    f, p = summaries[fusion], summaries[TRIPWIRE]
    overlap = ci_overlap(f.etapr_f1, p.etapr_f1)
    f_fa = f.false_alarms_per_day.value or 0.0
    p_fa = p.false_alarms_per_day.value or 0.0
    if not overlap and (f.etapr_f1.value or 0.0) > (p.etapr_f1.value or 0.0):
        return fusion, f"{fusion} eTaPR F1 CI is above PCA's on held-out"
    if overlap and f_fa < p_fa:
        return fusion, f"F1 CIs overlap; {fusion} has fewer false alarms/day ({f_fa:.2f} vs {p_fa:.2f})"
    return TRIPWIRE, f"{fusion} does not beat PCA by the ADR 0007 rule on held-out"


def stamp(name: str, started: datetime) -> str:
    return f"{name}-{started.strftime('%Y%m%dT%H%M%SZ')}"


def record_detectors(fitted: Fitted, run: Run) -> dict[str, object]:
    """Detector provenance, with the run's own git state (read once at the start of the run)."""
    return {n: {**p.record(), **run.git} for n, p in fitted.pipelines.items()}


def run_validation(plan: ValidationPlan, out_root: Path, started: datetime | None = None) -> Path:
    refuse_unread_release(plan.dataset_version)
    run = Run.start(plan.name, out_root, started)

    # 1. Train data only.
    fitted = fit_all(plan.detectors, plan.data_root, plan.dataset_version)
    # 2. Validation pile: score, then labels (allowed: this is the quiz).
    val = read_labels(
        plan.data_root,
        plan.dataset_version,
        score_splits(fitted, plan.data_root, plan.dataset_version, plan.validation_splits),
    )
    # 3. Choose every parameter on validation.
    choices: dict[str, cal.Choice] = {}
    for d in SINGLES:
        if d in fitted.pipelines:
            choices[d] = cal.calibrate_single(d, val, fitted.tail, fitted.anchors, plan.grid)
            log.info("chose %s", choices[d].rule)
    for kind in ("cascade", "and"):
        choices[kind] = cal.calibrate_pair(kind, val, fitted.tail, fitted.anchors, plan.grid)
        log.info("chose %s", choices[kind].rule)
    choices["blend"] = cal.calibrate_blend(val, fitted.tail, fitted.anchors, plan.grid)
    log.info("chose %s", choices["blend"].rule)
    fusion = cal.best_fusion([choices[k] for k in FUSIONS]).name
    frozen = Frozen(
        source_run_id=run.run_id,
        git_sha=run.git["git_sha"],
        dataset_version=plan.dataset_version,
        validation_splits=plan.validation_splits,
        choices=choices,
        best_fusion=fusion,
        hyperparameters_sha256=hyperparameter_hashes(plan.detectors),
    )
    (run.out / "frozen_params.json").write_text(frozen.model_dump_json(indent=2) + "\n")
    params_sha = frozen.params_sha256()
    log.info("parameters frozen: sha256=%s", params_sha)
    val_summary = summarise_all(choices, val, fitted, plan.bootstrap_resamples)
    sensitivity = noise_sensitivity(choices, val, fitted.tail, fitted.anchors)

    # 4. Only now: held-out pile, scored and labelled once.
    held = read_labels(
        plan.data_root,
        plan.dataset_version,
        score_splits(fitted, plan.data_root, plan.dataset_version, plan.heldout_splits),
    )
    held_summary = summarise_all(choices, held, fitted, plan.bootstrap_resamples)
    champ, reason = champion(held_summary, fusion)
    frozen = frozen.model_copy(update={"champion": champ, "champion_reason": reason})
    (run.out / "frozen.json").write_text(frozen.model_dump_json(indent=2) + "\n")

    report = {
        "run_id": run.run_id,
        "kind": "validation",
        "protocol": "ADR 0009",
        **run.provenance(plan),
        "params_sha256": params_sha,
        "anchors": fitted.anchors.model_dump(),
        "piles": {
            "validation": {k: v.model_dump() for k, v in val_summary.items()},
            "heldout": {k: v.model_dump() for k, v in held_summary.items()},
        },
        "champion": champ,
        "champion_reason": reason,
        "sensitivity": [s.model_dump() for s in sensitivity],
        "detectors": record_detectors(fitted, run),
    }
    (run.out / "report.json").write_text(json.dumps(report, indent=2, default=str) + "\n")
    (run.out / "report.md").write_text(render_markdown(report, choices))
    return run.out


def check_committed(paths: list[Path]) -> None:
    """These files must be in git as they stand: `git_dirty` alone does not notice an untracked one."""
    for path in paths:
        tracked = subprocess.run(
            ["git", "ls-files", "--error-unmatch", str(path)], cwd=path.parent, capture_output=True
        )
        changed = subprocess.run(["git", "diff", "--quiet", "HEAD", "--", str(path)], cwd=path.parent)
        if tracked.returncode or changed.returncode:
            raise RuntimeError(f"commit {path.name} first")


def run_exam(plan: ExamPlan, out_root: Path, started: datetime | None = None) -> Path:
    frozen_path = resolve(plan.frozen)
    frozen = Frozen.model_validate_json(frozen_path.read_text())
    if frozen.champion is None:
        raise ValueError(f"{frozen_path}: no champion; run the validation plan first")
    if frozen.params_sha256() != plan.expected_params_sha256:
        raise ValueError(
            f"{frozen_path}: parameters sha256 {frozen.params_sha256()} != {plan.expected_params_sha256} "
            "recorded in the exam plan; the frozen choices changed after they were frozen"
        )
    lock_name = f"{plan.name}-{plan.dataset_version}-{plan.expected_params_sha256[:12]}.lock"
    # Labels are spent for the whole release, whatever the plan is called. A plan that says it is not a clean
    # test may read them again, once under its own name.
    spent_by = lock_name if plan.post_exam else f"*-{plan.dataset_version}-*.lock"
    for lock_dir in (out_root, resolve(plan.results_dir)):
        for lock in lock_dir.glob(spent_by):
            raise RuntimeError(f"{lock} exists: exam labels were already read. The exam is spent.")
    check_same_hyperparameters(plan.detectors, plan.reference_detectors)
    check_frozen_hyperparameters(plan.detectors, frozen)
    configs = {*plan.detectors.values(), *plan.reference_detectors.values()}
    check_committed([frozen_path, *(resolve(p) for p in sorted(configs))])
    run = Run.start(plan.name, out_root, started)
    if run.git["git_dirty"] is not False:  # None: git could not be read
        raise RuntimeError("commit first: the exam runs once and must record the code it ran")

    # 1. New version's train data only: retrain, label-free anchors.
    fitted = fit_all(plan.detectors, plan.data_root, plan.dataset_version)
    # 2. Score the exam pile without labels.
    tracks = score_splits(fitted, plan.data_root, plan.dataset_version, plan.exam_splits)
    # 3. Lock, then read labels once.
    lock_text = (
        json.dumps(
            {
                "run_id": run.run_id,
                "labels_read_at": datetime.now(UTC).isoformat(),
                "params_sha256": plan.expected_params_sha256,
                "frozen_sha256": file_sha256(frozen_path),
                "git_sha": run.git["git_sha"],
            },
            indent=2,
        )
        + "\n"
    )
    results = resolve(plan.results_dir)
    for lock_dir in (out_root, results):
        lock_dir.mkdir(parents=True, exist_ok=True)
        (lock_dir / lock_name).write_text(lock_text)
    exam = read_labels(plan.data_root, plan.dataset_version, tracks)
    summary = summarise_all(frozen.choices, exam, fitted, plan.bootstrap_resamples)
    report = {
        "run_id": run.run_id,
        "kind": "post-exam (not a clean test)" if plan.post_exam else "exam",
        "notice": plan.notice,
        "protocol": frozen.protocol,
        **run.provenance(plan),
        "frozen_sha256": file_sha256(frozen_path),
        "frozen_source_run_id": frozen.source_run_id,
        "params_sha256": frozen.params_sha256(),
        "anchors": fitted.anchors.model_dump(),
        "piles": {"exam": {k: v.model_dump() for k, v in summary.items()}},
        "comparisons": {"exam": compare_to_reference(frozen.choices, exam, fitted, plan.bootstrap_resamples)},
        "champion": frozen.champion,
        "champion_reason": frozen.champion_reason,
        "detectors": record_detectors(fitted, run),
    }
    text = json.dumps(report, indent=2, default=str) + "\n"
    markdown = render_markdown(report, frozen.choices)
    for directory, stem in ((run.out, "report"), (results, plan.name)):
        (directory / f"{stem}.json").write_text(text)
        (directory / f"{stem}.md").write_text(markdown)
    return run.out


def _hyperparameters(path: Path) -> dict[str, object]:
    raw = load_config(resolve(path)).model_dump(mode="json")
    return {k: v for k, v in raw.items() if k not in ("data", "dataset_version")}


def check_same_hyperparameters(exam: dict[str, Path], reference: dict[str, Path]) -> None:
    """ADR 0009 item 7: the exam retrains with the same configs; only the data section may differ."""
    if set(exam) != set(reference):
        raise ValueError(f"exam detectors {sorted(exam)} != reference detectors {sorted(reference)}")
    for name in exam:
        a, b = _hyperparameters(exam[name]), _hyperparameters(reference[name])
        if a != b:
            raise ValueError(
                f"{name}: exam config differs from the frozen run's config beyond its data section"
            )


def hyperparameter_hashes(detectors: dict[str, Path]) -> dict[str, str]:
    return {
        name: hashlib.sha256(json.dumps(_hyperparameters(path), sort_keys=True).encode()).hexdigest()
        for name, path in detectors.items()
    }


def check_frozen_hyperparameters(detectors: dict[str, Path], frozen: Frozen) -> None:
    """Comparing with the reference configs misses an edit made to both files; the frozen record does not."""
    if frozen.hyperparameters_sha256 is None:
        return
    for name, sha in hyperparameter_hashes(detectors).items():
        if frozen.hyperparameters_sha256.get(name) != sha:
            raise ValueError(f"{name}: hyperparameters differ from the ones recorded in the frozen file")


def epochs_run(description: dict[str, Any]) -> int | dict[str, int] | None:
    """Training epochs of a detector; one count per network when it is made of several, None without any."""
    if "history" in description:
        return len(description["history"])
    models = description.get("models", {})
    return {name: len(part["history"]) for name, part in models.items() if "history" in part} or None


def seed_study(
    plan: ValidationPlan, frozen: Frozen, seeds: list[int], out_root: Path, detector: str = CONFIRM
) -> Path:
    """Retrain `detector` with each seed; score its frozen rule and the Phase 2 point (k = 1) on validation.

    Reads only train and validation data, so it can run at any time without touching held-out or exam labels.
    """
    refuse_unread_release(plan.dataset_version)
    out = out_root / stamp(f"{plan.name}-seeds", datetime.now(UTC))
    out.mkdir(parents=True, exist_ok=False)
    base = load_config(resolve(plan.detectors[detector]))
    source = {"detector": detector, "params_sha256": frozen.params_sha256(), **git_state()}
    rows: list[dict[str, object]] = []
    for seed in seeds:
        config = base.model_copy(update={"seed": seed})
        p = fit_pipeline(config)
        tail = [
            Track(s.split, s.timestamps, {detector: scores})
            for s, scores in zip(p.val_segments, p.val_scores, strict=True)
        ]
        fitted = Fitted({detector: p}, tail, compute_anchors(tail, {detector: p.threshold}))
        val = read_labels(
            plan.data_root,
            plan.dataset_version,
            score_splits(fitted, plan.data_root, plan.dataset_version, plan.validation_splits),
        )
        frozen_k = frozen.choices[detector].rule
        for label, rule in (("phase2 k=1", Single(detector=detector, k=1.0)), ("frozen", frozen_k)):
            s = summarise_all(
                {
                    label: cal.Choice(
                        name=label,
                        rule=rule,
                        val_f1=0,
                        val_f1_guarded=0,
                        val_false_alarms_per_day=0,
                        feasible=True,
                    )
                },
                val,
                fitted,
                1000,
            )[label]
            rows.append(
                {
                    **source,
                    "seed": seed,
                    "point": label,
                    "anchor": p.threshold,
                    "epochs": epochs_run(p.detector.describe()),
                    **{k: v for k, v in s.model_dump().items() if k in ("events_caught", "auroc")},
                    "etapr_f1": s.etapr_f1.value,
                    "false_alarms_per_day": s.false_alarms_per_day.value,
                    "median_ttd_s": s.median_ttd_s.value,
                }
            )
            log.info("seed=%d %s %s", seed, label, rows[-1])
    (out / "seeds.json").write_text(json.dumps(rows, indent=2) + "\n")
    return out
