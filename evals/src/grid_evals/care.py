"""ADR 0026: does the detector find real faults on real wind turbines?

One model per dataset, fitted on that turbine's own year. The retimed alarm line is chosen on the development
farm, frozen to disk, and only then are the held-out farms' labels read, once.
"""

from __future__ import annotations

import hashlib
import json
import logging
import multiprocessing
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from pathlib import Path

import numpy as np
import polars as pl
from grid_model.config import load_config
from grid_model.data import Normaliser, Segment, varying_tags
from grid_model.scoring import SECONDS_PER_DAY, causal_moving_average, runs, threshold_for_false_alarm_rate
from grid_model.train import build_detector
from pydantic import BaseModel, ConfigDict, Field

from grid_evals.care_data import (
    ROWS_PER_DAY,
    BoolArray,
    Event,
    FloatArray,
    IntArray,
    Machine,
    dataset_ids,
    load_machine,
    read_events,
)
from grid_evals.fusion import Single
from grid_evals.pipeline import Run
from grid_evals.plan import Frozen, file_sha256, resolve

log = logging.getLogger(__name__)

TAIL_FRACTION = 0.15
PURGE_ROWS = ROWS_PER_DAY
MIN_FIT_ROWS = 1000
SMOOTH_ROWS = 10
COUNTER_LINE = 72  # half a day of net evidence: the dataset's published criticality threshold
BUDGET_PER_30_DAYS = 1.0
SEED = 7
SHIPPED, RETIMED = "as_shipped", "retimed"


class CarePlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    dataset_version: str
    archive: Path
    archive_md5: str = Field(pattern=r"^[0-9a-f]{32}$")
    detectors: dict[str, Path]
    hai_frozen: Path = Field(description="Where each detector's as-shipped k comes from")
    development_farm: str
    heldout_farms: list[str] = Field(min_length=1)
    fault_log_status_farms: list[str] = Field(
        default_factory=list, description="Farms whose status column was derived from the fault log"
    )
    results_dir: Path
    k_min: float = 0.5
    k_max: float = 8.0
    k_steps: int = Field(default=64, ge=3)
    bootstrap_resamples: int = Field(default=2000, ge=1000)
    workers: int = Field(default=1, ge=1)


@dataclass(frozen=True)
class Scored:
    """One dataset's prediction rows, scored in units of each detector's own anchor."""

    farm: str
    event_id: int
    asset: int
    row_id: IntArray
    hours: FloatArray
    scores: dict[str, FloatArray]
    anchors: dict[str, float]
    incomplete: int


def score_machine(machine: Machine, detectors: dict[str, Path]) -> Scored:
    n = machine.train.shape[0]
    tail_from = n - int(n * TAIL_FRACTION)

    def segment(values: FloatArray) -> list[Segment]:
        return [Segment(str(machine.event_id), np.arange(values.shape[0]), values, None)]

    if tail_from - PURGE_ROWS < MIN_FIT_ROWS:
        raise ValueError(f"farm {machine.farm} dataset {machine.event_id}: only {n} usable training rows")

    fit = segment(machine.train[: tail_from - PURGE_ROWS])
    tags = varying_tags(fit, machine.tags)
    columns = [machine.tags.index(t) for t in tags]
    norm = Normaliser.fit(segment(fit[0].values[:, columns]), tags)
    fit_x, tail_x, prediction_x = (
        norm.transform(x[:, columns]) for x in (fit[0].values, machine.train[tail_from:], machine.prediction)
    )
    scores: dict[str, FloatArray] = {}
    anchors: dict[str, float] = {}
    for name, path in detectors.items():
        config = load_config(resolve(path))
        detector = build_detector(config, tags)
        detector.fit([fit_x], [tail_x])
        tail = causal_moving_average(detector.score(tail_x), SMOOTH_ROWS)
        # The shared rule counts a day as 86,400 rows; here a day is 144.
        per_day = config.scoring.target_false_alarms_per_day * SECONDS_PER_DAY / ROWS_PER_DAY
        anchor = threshold_for_false_alarm_rate([tail], per_day)
        anchors[name] = anchor
        raw = detector.score(prediction_x) if len(prediction_x) else np.empty(0)
        scores[name] = causal_moving_average(raw, SMOOTH_ROWS) / anchor
    return Scored(
        farm=machine.farm,
        event_id=machine.event_id,
        asset=machine.asset,
        row_id=machine.row_id,
        hours=machine.hours,
        scores=scores,
        anchors=anchors,
        incomplete=machine.incomplete,
    )


def _load_and_score(plan: CarePlan, key: tuple[str, int]) -> Scored:
    live_status = key[0] not in plan.fault_log_status_farms
    return score_machine(load_machine(resolve(plan.archive), *key, live_status=live_status), plan.detectors)


def counter_alarm(flags: BoolArray) -> BoolArray:
    """On once the up/down counter reaches COUNTER_LINE, off once it is back at 0. Uses no future rows."""
    alarm = np.zeros(flags.size, dtype=np.bool_)
    count, on = 0, False
    for i, flagged in enumerate(flags.tolist()):
        count = count + 1 if flagged else max(count - 1, 0)
        on = count >= COUNTER_LINE or (on and count > 0)
        alarm[i] = on
    return alarm


@dataclass(frozen=True)
class Outcome:
    """What one rule did on one dataset. `coverage` and `earliness` are 0 on a normal dataset."""

    farm: str
    event_id: int
    asset: int
    fault: bool
    alarmed: bool  # an alarm was on at some row of the labelled window
    already_on: bool  # and it had started before the window
    warning_hours: float | None
    false_alarms: int
    normal_days: float
    detected: bool  # CARE's own reading: the counter alarm fired at any row up to the window's end
    coverage: float
    earliness: float
    accuracy: float | None  # None when no row could be scored


def outcome(s: Scored, event: Event, detector: str, k: float, rule: str) -> Outcome:
    flags = s.scores[detector] > k
    counted = counter_alarm(flags)
    alarm = counted if rule == RETIMED else flags
    window = (s.row_id >= event.first_id) & (s.row_id <= event.last_id)
    hits = np.flatnonzero(alarm & window)
    # Time that counts for false alarms: all of a normal dataset, and a faulty one only before its window.
    quiet = s.row_id < event.first_id if event.fault else np.ones(flags.size, dtype=np.bool_)
    starts = runs(alarm)
    false_alarms = sum(bool(quiet[a]) for a, _ in starts)
    already_on = any(window[a:b].any() and not window[a] for a, b in starts)

    coverage = earliness = 0.0
    if event.fault:
        tp, fp = int((flags & window).sum()), int((flags & ~window).sum())
        fn = int((~flags & window).sum())
        coverage = 1.25 * tp / (1.25 * tp + 0.25 * fn + fp) if tp else 0.0
        ids = s.row_id[window]
        position = (ids - event.first_id) / max(event.last_id - event.first_id, 1)
        weight = np.minimum(1.0, 2.0 * (1.0 - position))
        earliness = float((weight * flags[window]).sum() / weight.sum()) if weight.sum() > 0 else 0.0
    return Outcome(
        farm=s.farm,
        event_id=s.event_id,
        asset=s.asset,
        fault=event.fault,
        alarmed=hits.size > 0,
        already_on=hits.size > 0 and already_on,
        warning_hours=float(event.end_hours - s.hours[hits[0]]) if event.fault and hits.size else None,
        false_alarms=false_alarms,
        normal_days=float(quiet.sum()) / ROWS_PER_DAY,
        detected=bool(counted[s.row_id <= event.last_id].any()),
        coverage=coverage,
        earliness=earliness,
        accuracy=float((~flags).mean()) if flags.size else None,
    )


class Metrics(BaseModel):
    faults: int
    faults_caught: int
    already_on: int
    normals: int
    normals_alarmed: int
    normals_already_on: int
    gap: float  # share of fault windows with an alarm minus share of normal windows with one
    false_alarms: int
    normal_days: float
    false_alarms_per_30_days: float
    median_warning_hours: float | None
    care: float
    coverage: float
    earliness: float
    reliability: float
    accuracy: float


def _mean(values: list[float]) -> float:
    return float(np.mean(values)) if values else 0.0


def measure(items: list[Outcome]) -> Metrics:
    faults = [o for o in items if o.fault]
    normals = [o for o in items if not o.fault]
    days = sum(o.normal_days for o in items)
    alarms = sum(o.false_alarms for o in items)
    warnings = [o.warning_hours for o in faults if o.warning_hours is not None]
    tp, fp = sum(o.detected for o in faults), sum(o.detected for o in normals)
    reliability = 1.25 * tp / (1.25 * tp + 0.25 * (len(faults) - tp) + fp) if tp else 0.0
    coverage, earliness = _mean([o.coverage for o in faults]), _mean([o.earliness for o in faults])
    accuracy = _mean([o.accuracy for o in normals if o.accuracy is not None])
    care = (coverage + earliness + reliability + 2 * accuracy) / 5
    if tp + fp == 0:
        care = 0.0
    elif accuracy < 0.5:
        care = accuracy
    return Metrics(
        faults=len(faults),
        faults_caught=sum(o.alarmed for o in faults),
        already_on=sum(o.already_on for o in faults),
        normals=len(normals),
        normals_alarmed=sum(o.alarmed for o in normals),
        normals_already_on=sum(o.already_on for o in normals),
        gap=_mean([float(o.alarmed) for o in faults]) - _mean([float(o.alarmed) for o in normals]),
        false_alarms=alarms,
        normal_days=days,
        false_alarms_per_30_days=alarms / days * 30 if days else 0.0,
        median_warning_hours=float(np.median(warnings)) if warnings else None,
        care=care,
        coverage=coverage,
        earliness=earliness,
        reliability=reliability,
        accuracy=accuracy,
    )


INTERVALS: dict[str, Callable[[Metrics], float]] = {
    "gap": lambda m: m.gap,
    "caught_share": lambda m: m.faults_caught / m.faults,
    "normal_alarmed_share": lambda m: m.normals_alarmed / m.normals,
    "false_alarms_per_30_days": lambda m: m.false_alarms_per_30_days,
    "care": lambda m: m.care,
}


def intervals(items: list[Outcome], resamples: int) -> dict[str, tuple[float, float]]:
    """95% percentile bootstrap over whole turbines. A resample without both kinds of dataset is redrawn."""
    turbines: dict[tuple[str, int], list[Outcome]] = {}
    for o in items:
        turbines.setdefault((o.farm, o.asset), []).append(o)
    groups = list(turbines.values())
    if len({o.fault for o in items}) < 2:
        raise ValueError("intervals need both fault and normal datasets")
    rng = np.random.default_rng(SEED)
    draws: list[Metrics] = []
    while len(draws) < resamples:
        picked = [o for i in rng.integers(len(groups), size=len(groups)) for o in groups[i]]
        if len({o.fault for o in picked}) == 2:
            draws.append(measure(picked))
    return {
        name: (
            float(np.percentile([read(d) for d in draws], 2.5)),
            float(np.percentile([read(d) for d in draws], 97.5)),
        )
        for name, read in INTERVALS.items()
    }


class CareChoice(BaseModel):
    k: float
    within_budget: bool
    guarded_care: float


def choose_k(scored: list[Scored], events: dict[int, Event], detector: str, grid: FloatArray) -> CareChoice:
    """Best CARE within the false-alarm budget, each value judged by the worst of its neighbourhood."""
    results = [
        measure([outcome(s, events[s.event_id], detector, k, RETIMED) for s in scored]) for k in grid.tolist()
    ]
    care = np.array([r.care for r in results])
    alarms = np.array([r.false_alarms_per_30_days for r in results])
    near = [slice(max(i - 1, 0), i + 2) for i in range(grid.size)]
    guarded = np.array([care[n].min() for n in near])
    worst_alarms = np.array([alarms[n].max() for n in near])
    ok = np.flatnonzero(worst_alarms <= BUDGET_PER_30_DAYS)
    if ok.size:
        best = max(ok.tolist(), key=lambda i: (guarded[i], grid[i]))
    else:
        best = max(range(grid.size), key=lambda i: (-worst_alarms[i], grid[i]))
    return CareChoice(k=float(grid[best]), within_budget=bool(ok.size), guarded_care=float(guarded[best]))


def shipped_ks(plan: CarePlan) -> dict[str, float]:
    frozen = Frozen.model_validate_json(resolve(plan.hai_frozen).read_text())
    ks: dict[str, float] = {}
    for name in plan.detectors:
        rule = frozen.choices[name].rule
        if not isinstance(rule, Single):
            raise ValueError(f"{name}: frozen rule is not a single detector's line")
        ks[name] = rule.k
    return ks


def _md5(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, lambda: hashlib.md5(usedforsecurity=False)).hexdigest()


def _score_farms(plan: CarePlan, farms: list[str]) -> list[Scored]:
    path = resolve(plan.archive)
    keys = [(farm, i) for farm in farms for i in dataset_ids(path, farm)]
    work = partial(_load_and_score, plan)
    if plan.workers == 1:
        return [work(k) for k in keys]
    # Not fork: a child forked after polars has started its threads waits for them forever.
    with ProcessPoolExecutor(plan.workers, mp_context=multiprocessing.get_context("spawn")) as pool:
        return list(pool.map(work, keys))


def _judge(
    scored: list[Scored], events: dict[str, dict[int, Event]], ks: dict[str, dict[str, float]]
) -> dict[str, dict[str, list[Outcome]]]:
    """rule -> detector -> outcomes."""
    unlabelled = [(s.farm, s.event_id) for s in scored if s.event_id not in events[s.farm]]
    if unlabelled:
        raise ValueError(f"datasets without a row in event_info.csv: {unlabelled}")
    return {
        rule: {
            d: [outcome(s, events[s.farm][s.event_id], d, k, rule) for s in scored] for d, k in by_det.items()
        }
        for rule, by_det in ks.items()
    }


def _save(scored: list[Scored], path: Path) -> None:
    """One row per dataset, so a report can be rebuilt without scoring again."""
    rows = [
        {**vars(s), "row_id": s.row_id.tolist(), "hours": s.hours.tolist()}
        | {"scores": [{"detector": d, "values": v.tolist()} for d, v in s.scores.items()]}
        | {"anchors": [{"detector": d, "value": v} for d, v in s.anchors.items()]}
        for s in scored
    ]
    pl.DataFrame(rows, infer_schema_length=None).write_parquet(path)


def _load(path: Path) -> list[Scored]:
    return [
        Scored(
            farm=r["farm"],
            event_id=r["event_id"],
            asset=r["asset"],
            row_id=np.array(r["row_id"], dtype=np.int64),
            hours=np.array(r["hours"], dtype=np.float64),
            scores={x["detector"]: np.array(x["values"], dtype=np.float64) for x in r["scores"]},
            anchors={x["detector"]: x["value"] for x in r["anchors"]},
            incomplete=r["incomplete"],
        )
        for r in pl.read_parquet(path).iter_rows(named=True)
    ]


def _lock_path(plan: CarePlan) -> Path:
    return resolve(plan.results_dir) / f"{plan.name}.lock"


def run_care(plan: CarePlan, out_root: Path, started: datetime | None = None) -> Path:
    """Choose k on the development farm, freeze it, score the held-out farms, then report once."""
    path, lock = resolve(plan.archive), _lock_path(plan)
    if lock.exists():
        raise RuntimeError(f"{lock} exists: the held-out farms' labels were already read. The test is spent.")
    if _md5(path) != plan.archive_md5:
        raise ValueError(f"{path} is not CARE to Compare {plan.dataset_version}: MD5 differs")
    run = Run.start(plan.name, out_root, started)

    farm = plan.development_farm
    development = _score_farms(plan, [farm])
    _save(development, run.out / "development.parquet")
    labels = {farm: read_events(path, farm)}
    grid = np.geomspace(plan.k_min, plan.k_max, plan.k_steps)
    chosen = {d: choose_k(development, labels[farm], d, grid) for d in plan.detectors}
    frozen = {
        "protocol": "ADR 0026",
        "run_id": run.run_id,
        "started_at": run.started.isoformat(),
        **run.git,
        "plan": plan.model_dump(mode="json"),
        "k": {SHIPPED: shipped_ks(plan), RETIMED: {d: c.k for d, c in chosen.items()}},
        "chosen": {d: c.model_dump() for d, c in chosen.items()},
    }
    (run.out / "frozen.json").write_text(json.dumps(frozen, indent=2) + "\n")
    log.info("frozen: %s", frozen["k"])
    _save(_score_farms(plan, plan.heldout_farms), run.out / "heldout.parquet")
    return report_care(plan, run.out)


def report_care(plan: CarePlan, run_dir: Path) -> Path:
    """Read the held-out labels and write the report from a run's frozen lines and saved scores.

    The lock names the exact scores and lines, so a report that failed to parse or render can be redone on
    them and on nothing else.
    """
    path, results, lock = resolve(plan.archive), resolve(plan.results_dir), _lock_path(plan)
    frozen = json.loads((run_dir / "frozen.json").read_text())
    ks: dict[str, dict[str, float]] = frozen["k"]
    sealed = {
        "run_id": frozen["run_id"],
        "frozen_sha256": file_sha256(run_dir / "frozen.json"),
        "heldout_scores_sha256": file_sha256(run_dir / "heldout.parquet"),
    }
    if lock.exists() and json.loads(lock.read_text()) != sealed:
        raise RuntimeError(f"{lock} was written for other scores or lines. The test is spent.")
    results.mkdir(parents=True, exist_ok=True)
    lock.write_text(json.dumps(sealed, indent=2) + "\n")

    development, heldout = _load(run_dir / "development.parquet"), _load(run_dir / "heldout.parquet")
    events = {f: read_events(path, f) for f in (plan.development_farm, *plan.heldout_farms)}
    groups = {"development": development, "heldout": heldout}
    groups |= {f"farm_{f}": [s for s in heldout if s.farm == f] for f in plan.heldout_farms}
    piles: dict[str, object] = {}
    for name, scored in groups.items():
        judged = _judge(scored, events, ks)
        piles[name] = {
            rule: {
                d: {
                    **measure(items).model_dump(),
                    "ci95": intervals(items, plan.bootstrap_resamples),
                    "outcomes": [vars(o) for o in items] if name in ("development", "heldout") else None,
                }
                for d, items in by_det.items()
            }
            for rule, by_det in judged.items()
        }
    report: dict[str, object] = {
        **frozen,
        "datasets": [
            {
                "farm": s.farm,
                "event_id": s.event_id,
                "rows": int(s.row_id.size),
                "rows_incomplete": s.incomplete,
                "anchors": s.anchors,
            }
            for s in (*development, *heldout)
        ],
        "piles": piles,
    }
    text = json.dumps(report, indent=1) + "\n"
    markdown = render(report)
    for folder, stem in ((run_dir, "report"), (results, plan.name)):
        (folder / f"{stem}.json").write_text(text)
        (folder / f"{stem}.md").write_text(markdown)
    return run_dir


def render(report: dict[str, object]) -> str:
    piles: dict[str, dict[str, dict[str, dict[str, object]]]] = report["piles"]  # pyright: ignore[reportAssignmentType]
    lines = [
        f"# Real wind turbines (ADR 0026): `{report['run_id']}`",
        "",
        f"Git `{report['git_sha']}`, dirty: {report['git_dirty']}.",
        "Data: CARE to Compare v6 (Gück et al.), CC BY-SA 4.0.",
        "",
    ]
    titles = {"heldout": "Held-out farms, pooled", "development": "Development farm (k chosen here)"}
    for name in ("heldout", *(p for p in piles if p.startswith("farm_")), "development"):
        lines += [
            f"## {titles.get(name, name.replace('_', ' ').capitalize())}",
            "",
            "| Rule | Detector | Faults caught (already on) | Normal windows alarmed (already on) "
            "| Gap (95% CI) | False alarms / turbine / 30 days | Median warning | CARE |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for rule, by_det in piles[name].items():
            for detector, row in by_det.items():
                m = Metrics.model_validate({k: v for k, v in row.items() if k in Metrics.model_fields})
                ci: dict[str, tuple[float, float]] = row["ci95"]  # pyright: ignore[reportAssignmentType]
                warning = "-" if m.median_warning_hours is None else f"{m.median_warning_hours / 24:.1f} days"
                low, high = ci["gap"]
                lines.append(
                    f"| {rule.replace('_', ' ')} | {detector} | {m.faults_caught}/{m.faults} "
                    f"({m.already_on}) | {m.normals_alarmed}/{m.normals} ({m.normals_already_on}) "
                    f"| {m.gap:+.2f} [{low:+.2f}, {high:+.2f}] "
                    f"| {m.false_alarms_per_30_days:.2f} | {warning} | {m.care:.2f} |"
                )
        lines.append("")
    return "\n".join(lines)
