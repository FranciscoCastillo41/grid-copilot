"""Did drift cause the healthy-turbine alarms of ADR 0026? Exploratory: made on farms whose labels are spent.

Every variant is scored without an alarm line: a dataset's severity is the highest line at which the counter
alarm still fires inside its labelled window. AUC is the chance that a faulty window outranks a healthy one.
"""

from __future__ import annotations

import json
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from pathlib import Path

import numpy as np
from grid_model.config import PCAConfig, load_config
from grid_model.data import Normaliser, Segment, varying_tags
from grid_model.models.pca import PCADetector
from grid_model.scoring import SECONDS_PER_DAY, causal_moving_average, threshold_for_false_alarm_rate

from grid_evals.care import (
    PURGE_ROWS,
    RETIMED,
    SEED,
    SMOOTH_ROWS,
    TAIL_FRACTION,
    CarePlan,
    counter_alarm,
)
from grid_evals.care_data import (
    ROWS_PER_DAY,
    BoolArray,
    Event,
    FloatArray,
    dataset_ids,
    load_machine,
    read_events,
)
from grid_evals.pipeline import Run
from grid_evals.plan import resolve

STATIC, OFFSET_CORRECTED, FIRST_HALF = "static", "offset_corrected", "first_half"
MEANING = {
    STATIC: "As scored in ADR 0026",
    OFFSET_CORRECTED: "Each sensor's offset corrected, learned from the 14 days of rows before the window",
    FIRST_HALF: "Model fitted on the first half of the training year only (older, less data, fewer seasons)",
}
LINES = np.geomspace(0.3, 60, 90)
MOSTLY_ON = 0.5
OFFSET_ROWS = 14 * ROWS_PER_DAY


@dataclass(frozen=True)
class Severity:
    farm: str
    event_id: int
    asset: int
    fault: bool
    severity: dict[str, float]
    flagged: dict[str, float]  # share of prediction rows above the frozen line
    alarmed: dict[str, bool]  # a counter alarm at the frozen line is on somewhere in the window


def severity(scores: FloatArray, window: BoolArray) -> float:
    """The highest line at which a counter alarm is on somewhere in the window; 0 when none is."""
    fires = [k for k in LINES.tolist() if bool((counter_alarm(scores > k) & window).any())]
    return max(fires, default=0.0)


def variants(
    train: FloatArray, prediction: FloatArray, before: BoolArray, tags: list[str], config: PCAConfig
) -> dict[str, FloatArray]:
    """Anchor-relative scores of the prediction rows. All calibrate on the last 15% of training.

    `before` marks the prediction rows ahead of the labelled window. The offset is learned from those and the
    end of training only: learned from the window itself, it would erase a lasting fault along with the drift.
    """
    tail_from = train.shape[0] - int(train.shape[0] * TAIL_FRACTION)
    ends = {STATIC: tail_from - PURGE_ROWS, FIRST_HALF: train.shape[0] // 2}
    out: dict[str, FloatArray] = {}
    for name, end in ends.items():
        fit = [Segment("fit", np.arange(end), train[:end], None)]
        kept = varying_tags(fit, tags)
        columns = [tags.index(t) for t in kept]
        norm = Normaliser.fit([Segment("fit", np.arange(end), train[:end, columns], None)], kept)
        fit_x, tail_x, prediction_x = (
            norm.transform(x[:, columns]) for x in (train[:end], train[tail_from:], prediction)
        )
        detector = PCADetector(config, SEED)
        detector.fit([fit_x], [tail_x])
        assert detector.scale is not None
        scale = detector.scale
        tail = causal_moving_average(detector.score(tail_x), SMOOTH_ROWS)
        anchor = threshold_for_false_alarm_rate([tail], SECONDS_PER_DAY / ROWS_PER_DAY)

        def relative(residual: FloatArray, scale: FloatArray = scale, anchor: float = anchor) -> FloatArray:
            return causal_moving_average(np.max(np.abs(residual) / scale, axis=1), SMOOTH_ROWS) / anchor

        residual = detector.residual(prediction_x)
        out[name] = relative(residual)
        if name == STATIC:
            history = np.concatenate([detector.residual(tail_x), residual[before]])
            out[OFFSET_CORRECTED] = relative(residual - np.median(history[-OFFSET_ROWS:], axis=0))
    return out


def auc(values: FloatArray, fault: BoolArray) -> float:
    """Chance that a random faulty dataset scores above a random healthy one; ties count half."""
    sick, healthy = values[fault][:, None], values[~fault][None, :]
    return float(np.mean((sick > healthy) + 0.5 * (sick == healthy)))


def _measure(archive: Path, k: float, config: PCAConfig, key: tuple[str, int, Event]) -> Severity:
    farm, event_id, event = key
    machine = load_machine(archive, farm, event_id)
    window = (machine.row_id >= event.first_id) & (machine.row_id <= event.last_id)
    before = machine.row_id < event.first_id
    scores = variants(machine.train, machine.prediction, before, machine.tags, config)
    return Severity(
        farm=farm,
        event_id=event_id,
        asset=machine.asset,
        fault=event.fault,
        severity={name: severity(s, window) for name, s in scores.items()},
        flagged={name: float((s > k).mean()) for name, s in scores.items()},
        alarmed={name: bool((counter_alarm(s > k) & window).any()) for name, s in scores.items()},
    )


@dataclass(frozen=True)
class Row:
    auc: float
    auc_ci95: tuple[float, float]
    minus_static: float
    minus_static_ci95: tuple[float, float]
    auc_by_farm: dict[str, float]
    faults_alarmed: int
    faults: int
    healthy_alarmed: int
    healthy_mostly_on: int
    healthy: int


def summarise(items: list[Severity], resamples: int) -> dict[str, Row]:
    """AUC per variant and its difference from static, with paired intervals over whole turbines."""
    fault = np.array([s.fault for s in items])
    farm = np.array([s.farm for s in items])
    turbine = np.array([f"{s.farm}{s.asset}" for s in items])
    groups = [np.flatnonzero(turbine == t) for t in np.unique(turbine)]
    rng = np.random.default_rng(SEED)
    draws: list[np.ndarray] = []
    while len(draws) < resamples:
        rows = np.concatenate([groups[i] for i in rng.integers(len(groups), size=len(groups))])
        if 0 < fault[rows].sum() < rows.size:
            draws.append(rows)

    def interval(values: list[float]) -> tuple[float, float]:
        return float(np.percentile(values, 2.5)), float(np.percentile(values, 97.5))

    values = {name: np.array([s.severity[name] for s in items]) for name in MEANING}
    drawn = {name: [auc(v[rows], fault[rows]) for rows in draws] for name, v in values.items()}
    return {
        name: Row(
            auc=auc(v, fault),
            auc_ci95=interval(drawn[name]),
            minus_static=auc(v, fault) - auc(values[STATIC], fault),
            minus_static_ci95=interval([a - b for a, b in zip(drawn[name], drawn[STATIC], strict=True)]),
            auc_by_farm={f: auc(v[farm == f], fault[farm == f]) for f in np.unique(farm).tolist()},
            faults_alarmed=sum(s.alarmed[name] for s in items if s.fault),
            faults=int(fault.sum()),
            healthy_alarmed=sum(s.alarmed[name] for s in items if not s.fault),
            healthy_mostly_on=sum(s.flagged[name] > MOSTLY_ON for s in items if not s.fault),
            healthy=int((~fault).sum()),
        )
        for name, v in values.items()
    }


def run_drift(plan: CarePlan, out_root: Path, started: datetime | None = None) -> Path:
    archive, results = resolve(plan.archive), resolve(plan.results_dir)
    exam = json.loads((results / f"{plan.name}.json").read_text())  # fails unless the exam was already run
    config = load_config(resolve(plan.detectors["pca"])).model
    if not isinstance(config, PCAConfig):
        raise TypeError("the drift study is about the PCA detector")
    run = Run.start(f"{plan.name}-drift", out_root, started)
    events = {farm: read_events(archive, farm) for farm in plan.heldout_farms}
    keys = [(farm, i, events[farm][i]) for farm in plan.heldout_farms for i in dataset_ids(archive, farm)]
    work = partial(_measure, archive, exam["k"][RETIMED]["pca"], config)
    with ProcessPoolExecutor(plan.workers, mp_context=multiprocessing.get_context("spawn")) as pool:
        items = list(pool.map(work, keys))
    summary = summarise(items, plan.bootstrap_resamples)
    report = {
        "run_id": run.run_id,
        "exam_run_id": exam["run_id"],
        **run.git,
        "summary": {name: vars(row) for name, row in summary.items()},
        "datasets": [vars(s) for s in items],
    }
    lines = [
        f"# Did drift cause the healthy-turbine alarms? `{run.run_id}`",
        "",
        f"Git `{run.git['git_sha']}`, dirty: {run.git['git_dirty']}. Exploratory: farms B and C, whose",
        f"labels `{exam['run_id']}` had already spent. Data: CARE to Compare v6 (Gück et al., CC BY-SA 4.0).",
        "",
        "AUC is the chance that a faulty window outranks a healthy one, at no particular alarm line (0.5 is",
        "a coin flip).",
        "",
        "| Variant | AUC (95% CI) | Minus static (95% CI) | AUC by farm | Faults alarmed | Healthy alarmed "
        "| Healthy flagged over half the time |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, row in summary.items():
        low, high = row.auc_ci95
        d_low, d_high = row.minus_static_ci95
        lines.append(
            f"| {MEANING[name]} | {row.auc:.2f} [{low:.2f}, {high:.2f}] "
            f"| {row.minus_static:+.2f} [{d_low:+.2f}, {d_high:+.2f}] "
            f"| {', '.join(f'{f} {a:.2f}' for f, a in row.auc_by_farm.items())} "
            f"| {row.faults_alarmed}/{row.faults} | {row.healthy_alarmed}/{row.healthy} "
            f"| {row.healthy_mostly_on}/{row.healthy} |"
        )
    text, markdown = json.dumps(report, indent=1) + "\n", "\n".join(lines) + "\n"
    for folder, stem in ((run.out, "report"), (results, f"{plan.name}-drift")):
        (folder / f"{stem}.json").write_text(text)
        (folder / f"{stem}.md").write_text(markdown)
    return run.out
