"""ADR 0027: do siblings, temperature models and relearning tell sick turbines from healthy ones?

`develop` chooses the alarm lines on seven turbines in 2017 and writes them to a file. `exam` reads the other
fourteen once. `hot_models` holds the detectors, `hot_data` the reading.
"""

from __future__ import annotations

import json
import logging
import subprocess
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import numpy.typing as npt
import polars as pl
from grid_model.config import PCAConfig, load_config
from grid_model.scoring import causal_moving_average, runs
from pydantic import BaseModel, ConfigDict, Field

from grid_evals.care import COUNTER_LINE
from grid_evals.hot_data import (
    STEP,
    Alarm,
    BoolArray,
    Farm,
    FloatArray,
    IntArray,
    alarm_log,
    downtime,
    fields,
    limits,
    load,
    temperature_tags,
)
from grid_evals.hot_models import (
    DAY,
    SEED,
    SMOOTH_ROWS,
    ArmScores,
    Copy,
    Inputs,
    operating_inputs,
    pca_arm,
    relearning_arm,
    static_arms,
    temperatures,
)
from grid_evals.pipeline import Run
from grid_evals.plan import resolve

log = logging.getLogger(__name__)

MEANING = {
    "A": "Static PCA on every sensor (ADR 0026)",
    "B": "Static temperature models",
    "C": "B, minus the siblings' median",
    "D": "C, relearned monthly",
    "E": "C, relearned monthly behind the guard",
}
START, TUNE_FROM = datetime(2016, 1, 1, tzinfo=UTC), datetime(2017, 1, 1, tzinfo=UTC)
TUNE_TO = datetime(2018, 1, 1, tzinfo=UTC)
AGED_FROM, EXAM_TO = datetime(2020, 1, 1, tzinfo=UTC), datetime(2022, 7, 1, tzinfo=UTC)
LAST_RAMP_START = datetime(2021, 12, 31, tzinfo=UTC)
RETROFIT = {"T13": datetime(2021, 9, 23, tzinfo=UTC)}  # new blade parts: a different machine from here on
SIBLINGS = 6
GRID = np.geomspace(0.25, 16, 64)
BUDGETS = (1.0, 2.0, 3.0)
MAX_ALARM_SHARE = 0.01
MAX_NOTICES_PER_YEAR = 1.0
MARGIN = 0.01  # claim 1: C's alarm share may be at most one point above B's
RUN_UP, AFTER_STOP, LONG_STOP, JOIN = 60 * DAY, 14 * DAY, DAY, DAY // 4
RAMP = 180 * DAY
NEAR = 30 * DAY
NEAR_NOTICE = 62 * DAY  # notices come monthly, so one step early or late must still count as the same
UNSCORED = 7 * DAY
FAULTS = ["wtc_HSGenTmp_mean", "wtc_GenBeGTm_mean", "wtc_MainBTmp_mean", "wtc_GeOilTmp_mean"]
SIZES = (5.0, 10.0)
FARM_WIDE = 5
NOT_FAULTS = {20, 25, 102, 1005, 3130, 8000, 8210, 8230, 8234, 8235, 8236, 10105}
RESAMPLES = 2000


class HotPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    raw: Path
    processed: Path
    detector: Path
    development: list[str]
    heldout: list[str]
    frozen: Path
    results_dir: Path


class HotFrozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source_run_id: str
    git_sha: str
    k: dict[str, float]
    budget: float
    k_met: dict[str, bool]
    alarm_share: dict[str, float]
    notices_per_turbine_year: dict[str, float]


# Alarms


def counter_alarms(flags: BoolArray, scored: BoolArray, reset: BoolArray) -> BoolArray:
    """`care.counter_alarm` for many series ([time, series]), with the count capped at the alarm level.

    Uncapped, an alarm would take as long again to clear as it had lasted, which over years means it never
    does. A row without a score holds the count. A `reset` row clears it.
    """
    alarm = np.zeros(flags.shape, dtype=np.bool_)
    count = np.zeros(flags.shape[1], dtype=np.int64)
    on = np.zeros(flags.shape[1], dtype=np.bool_)
    step = np.where(flags, 1, -1) * scored
    for t in range(flags.shape[0]):
        count = np.clip(count + step[t], 0, COUNTER_LINE)
        count[reset[t]] = 0
        on = (count >= COUNTER_LINE) | (on & (count > 0))
        alarm[t] = on
    return alarm


def lasting(missing: BoolArray, rows: int) -> BoolArray:
    """Where `missing` has held for at least `rows` rows: there the alarm counter is cleared."""
    out = np.zeros_like(missing)
    for i in range(missing.shape[1]):
        for a, b in runs(missing[:, i]):
            out[a + rows - 1 : b, i] = True
    return out


def smooth(relative: FloatArray) -> FloatArray:
    return np.column_stack(
        [causal_moving_average(relative[:, i], SMOOTH_ROWS) for i in range(relative.shape[1])]
    )


def alarms(relative: FloatArray, reset: BoolArray, k: float) -> BoolArray:
    smoothed = smooth(relative)
    scored = np.isfinite(smoothed)
    clear = reset | lasting(~scored, UNSCORED)
    return counter_alarms(np.where(scored, smoothed, 0.0) > k, scored, clear)


# Stops and healthy time


@dataclass(frozen=True)
class Stop:
    turbine: int
    start: int
    stop: int


def find_stops(down: BoolArray) -> list[Stop]:
    """At least 24 h of downtime, joining spells less than 6 h apart."""
    out: list[Stop] = []
    for i in range(down.shape[1]):
        joined: list[list[int]] = []
        for a, b in runs(down[:, i]):
            if joined and a - joined[-1][1] < JOIN:
                joined[-1][1] = b
            else:
                joined.append([a, b])
        out += [Stop(i, a, b) for a, b in joined if int(down[a:b, i].sum()) >= LONG_STOP]
    return out


def healthy_time(rows: int, turbines: int, stops: list[Stop]) -> BoolArray:
    """Outside the 60 days before and the 14 days after every long stop, whatever its cause."""
    healthy = np.ones((rows, turbines), dtype=np.bool_)
    for s in stops:
        healthy[max(s.start - RUN_UP, 0) : s.stop + AFTER_STOP, s.turbine] = False
    return healthy


def component_stops(
    stops: list[Stop], log_of: list[Alarm], turbines: list[str], farm: BoolArray
) -> list[Stop]:
    """Item 7: drop stops shared by 5 or more turbines and those whose longest alarm is not a fault."""
    kept: list[Stop] = []
    for s in stops:
        hour = s.start - s.start % 6
        if int(farm[hour : hour + 6].any(axis=0).sum()) >= FARM_WIDE:
            continue
        begin, end = START + s.start * STEP, START + s.stop * STEP
        overlaps = [
            (min(a.end, end) - max(a.start, begin), a.code)
            for a in log_of
            if a.turbine == turbines[s.turbine] and a.start < end and a.end > begin
        ]
        if not overlaps or max(overlaps)[1] not in NOT_FAULTS:
            kept.append(s)
    return kept


# Layout


def positions(raw: Path, turbines: list[str]) -> FloatArray:
    """East and north in kilometres."""
    frame = pl.read_csv(raw / "Hill_of_Towie_turbine_metadata.csv", encoding="utf8-lossy")
    place = {r["Turbine Name"]: (r["Longitude"], r["Latitude"]) for r in frame.iter_rows(named=True)}
    degrees = np.array([place[t] for t in turbines])
    return degrees * [111.32 * np.cos(np.radians(degrees[:, 1].mean())), 111.32]


def by_distance(places: FloatArray) -> IntArray:
    """For each turbine, the others, nearest first."""
    apart = np.linalg.norm(places[:, None] - places[None], axis=2)
    return np.argsort(apart, axis=1, kind="stable")[:, 1:]


def month_starts(first: datetime, last: datetime) -> list[int]:
    out: list[int] = []
    when = first
    while when <= last:
        out.append((when - START) // STEP)
        when = when.replace(year=when.year + when.month // 12, month=when.month % 12 + 1)
    return out


@dataclass(frozen=True)
class Group:
    """One group of turbines, read and ready to score. Siblings come from the same group."""

    farm: Farm
    targets: list[str]
    inputs: Inputs
    healthy: BoolArray
    reset: BoolArray
    stops: list[Stop]
    nearest: IntArray


def read_group(plan: HotPlan, turbines: list[str], end: datetime) -> Group:
    raw, processed = resolve(plan.raw), resolve(plan.processed)
    tags = [c for columns in fields(raw).values() for c in columns if c.endswith("_mean")]
    farm = load(processed, tags, limits(raw), turbines, START, end)
    for name, when in RETROFIT.items():
        if name in turbines and when < end:
            farm.values[farm.row(when) :, turbines.index(name)] = np.nan
            farm.running[farm.row(when) :, turbines.index(name)] = False
    rows = farm.running.shape[0]
    # Healthy time looks 60 days ahead, so the stops are read that much further than the readings.
    stops = [
        s
        for s in find_stops(downtime(raw, turbines, START, end + RUN_UP * STEP))
        if (when := RETROFIT.get(turbines[s.turbine])) is None or s.start < farm.row(when)
    ]
    targets = temperature_tags(raw)
    nearest = by_distance(positions(raw, turbines))
    return Group(
        farm=farm,
        targets=targets,
        inputs=Inputs(operating_inputs(farm), temperatures(farm, targets), nearest[:, :SIBLINGS]),
        healthy=healthy_time(rows + RUN_UP, len(turbines), stops)[:rows] & farm.running,
        reset=lasting(~farm.ready, LONG_STOP),
        stops=stops,
        nearest=nearest,
    )


def _pca(plan: HotPlan) -> PCAConfig:
    config = load_config(resolve(plan.detector)).model
    if not isinstance(config, PCAConfig):
        raise TypeError("arm A is the PCA detector")
    return config


# Tuning


def without_worst(on: IntArray, counted: IntArray) -> float:
    """Share of time in alarm over all turbines but the one most in alarm, which may itself be sick."""
    keep = np.arange(on.size) != np.argmax(on / np.maximum(counted, 1))
    return float(on[keep].sum() / counted[keep].sum())


def choose_line(shares: list[float]) -> tuple[int, bool]:
    """The lowest line within the budget together with both neighbours; the highest line if none is."""
    ok = [s <= MAX_ALARM_SHARE for s in shares]
    for i in range(len(ok)):
        if all(ok[max(i - 1, 0) : i + 2]):
            return i, True
    return len(ok) - 1, False


def run_hot_develop(plan: HotPlan, out_root: Path, started: datetime | None = None) -> Path:
    if resolve(plan.frozen).exists():
        raise RuntimeError(f"{plan.frozen} exists: the lines are already chosen")
    run = Run.start(f"{plan.name}-develop", out_root, started)
    group = read_group(plan, plan.development, TUNE_TO)
    train = slice(0, group.farm.row(TUNE_FROM))
    tune = slice(train.stop, group.farm.row(TUNE_TO))
    months = month_starts(TUNE_FROM, TUNE_TO)
    scored = {"A": pca_arm(group.farm, group.targets, [], train, _pca(plan))}
    scored |= static_arms(group.inputs, [], train)
    scored["D"] = relearning_arm(group.inputs, [], train, months, None)
    guarded = {b: relearning_arm(group.inputs, [], train, months, b) for b in BUDGETS}
    notices = {b: len(arm.notices) / len(plan.development) for b, arm in guarded.items()}
    budget = next((b for b in BUDGETS if notices[b] <= MAX_NOTICES_PER_YEAR), BUDGETS[-1])
    scored["E"] = guarded[budget]

    healthy = group.healthy[tune]
    k: dict[str, float] = {}
    met: dict[str, bool] = {}
    share: dict[str, float] = {}
    for name, arm in scored.items():
        counted = healthy & np.isfinite(arm.base[tune])
        on = [
            (alarms(arm.base[tune], group.reset[tune], line) & counted).sum(axis=0) for line in GRID.tolist()
        ]
        shares = [without_worst(rows, counted.sum(axis=0)) for rows in on]
        at, met[name] = choose_line(shares)
        k[name], share[name] = float(GRID[at]), shares[at]
        per_turbine = on[at] / np.maximum(counted.sum(axis=0), 1)
        log.info("arm %s alarm share by turbine: %s", name, np.round(per_turbine, 4).tolist())
        log.info("arm %s: k=%.3f alarm share=%.4f met=%s", name, k[name], share[name], met[name])
    frozen = HotFrozen(
        source_run_id=run.run_id,
        git_sha=run.git["git_sha"],
        k=k,
        budget=budget,
        k_met=met,
        alarm_share=share,
        notices_per_turbine_year={str(b): n for b, n in notices.items()},
    )
    text = frozen.model_dump_json(indent=2) + "\n"
    (run.out / "frozen.json").write_text(text)
    resolve(plan.frozen).write_text(text)
    return run.out


# The exam


def draw_copies(farm: Farm, targets: list[str], first: int) -> list[Copy]:
    """Item 8: four temperatures by two sizes per turbine, each from its own random day."""
    rng = np.random.default_rng(SEED)
    out: list[Copy] = []
    for i, name in enumerate(farm.turbines):
        last = farm.row(LAST_RAMP_START)
        if name in RETROFIT:
            last = min(last, farm.row(RETROFIT[name]) - RAMP)
        for tag in FAULTS:
            for size in SIZES:
                start = first + DAY * int(rng.integers(0, (last - first) // DAY + 1))
                out.append(Copy(i, targets.index(tag), size, start, start + RAMP))
    return out


def near(events: BoolArray, within: int) -> BoolArray:
    """Rows within `within` rows of an event, before or after."""
    total = np.concatenate([[0], np.cumsum(events)])
    at = np.arange(events.size)
    return total[np.minimum(at + within + 1, events.size)] > total[np.maximum(at - within, 0)]


@dataclass(frozen=True)
class ArmResult:
    alarm: BoolArray  # [time, turbine]
    scored: BoolArray  # [time, turbine]
    notices: list[tuple[int, int]]  # turbine, row
    caught_after_days: list[float | None]  # per copy, from the start of its ramp, by alarm or notice
    caught_by_alarm: list[bool]  # per copy, by an alarm alone


def judge(arm: ArmScores, copies: list[Copy], reset: BoolArray, k: float) -> ArmResult:
    """Alarms of the untouched turbines, and which copies were caught that the untouched turbine was not."""
    turbines = arm.base.shape[1]
    lanes = [arm.base[:, i] for i in range(turbines)]
    for copy, scores in zip(copies, arm.copies, strict=True):
        lane = arm.base[:, copy.turbine].copy()
        lane[copy.start : copy.stop] = scores
        lanes.append(lane)
    owner = [*range(turbines), *(c.turbine for c in copies)]
    on = alarms(np.column_stack(lanes), reset[:, owner], k)
    base = on[:, :turbines]
    caught: list[float | None] = []
    by_alarm: list[bool] = []
    for j, copy in enumerate(copies):
        noticed = np.zeros(base.shape[0], dtype=np.bool_)
        noticed[[n.row for n in arm.notices if n.turbine == copy.turbine]] = True
        own = near(base[:, copy.turbine], NEAR) | near(noticed, NEAR_NOTICE)
        named = np.zeros(base.shape[0], dtype=np.bool_)
        named[[n.row for n in arm.copy_notices[j] if copy.target in n.targets]] = True
        ramp = slice(copy.start, copy.stop)
        alarm = np.flatnonzero(on[ramp, turbines + j] & ~own[ramp])
        either = np.flatnonzero((on[ramp, turbines + j] | named[ramp]) & ~own[ramp])
        caught.append(float(either[0] / DAY) if either.size else None)
        by_alarm.append(bool(alarm.size))
    return ArmResult(base, np.isfinite(arm.base), [(n.turbine, n.row) for n in arm.notices], caught, by_alarm)


@dataclass(frozen=True)
class Pair:
    """The run-up to a real stop, and healthy time on another turbine over the same dates."""

    turbine: int
    twin: int
    start: int
    stop: int


def match_run_ups(stops: list[Stop], group: Group, first: int) -> list[Pair]:
    rows = group.healthy.shape[0]
    calm = healthy_time(rows, group.healthy.shape[1], group.stops)
    for i, name in enumerate(group.farm.turbines):
        if name in RETROFIT:
            calm[group.farm.row(RETROFIT[name]) :, i] = False
    pairs: list[Pair] = []
    for s in stops:
        a = s.start - RUN_UP
        if a < first or s.start > rows:
            continue  # the readings do not hold its whole run-up
        if any(o.turbine == s.turbine and o.start < s.start and o.stop + AFTER_STOP > a for o in group.stops):
            continue  # still settling from an earlier stop, which healthy time on a twin never is
        twins = [int(i) for i in group.nearest[s.turbine] if calm[a : s.start, i].all()]
        if twins:
            pairs.append(Pair(s.turbine, twins[0], a, s.start))
    return pairs


Weights = npt.NDArray[np.float64]


class Bootstrap:
    """95% intervals over turbines crossed with calendar quarters: turbines share the weather."""

    def __init__(self, turbines: int, quarters: int) -> None:
        rng = np.random.default_rng(SEED)
        t = rng.multinomial(turbines, np.full(turbines, 1 / turbines), RESAMPLES)
        q = rng.multinomial(quarters, np.full(quarters, 1 / quarters), RESAMPLES)
        self.weights: list[Weights] = [np.outer(a, b).astype(np.float64) for a, b in zip(t, q, strict=True)]
        self.one: Weights = np.ones((turbines, quarters))

    def interval(self, statistic: Callable[[Weights], float]) -> tuple[float, tuple[float, float]]:
        draws = np.array([statistic(w) for w in self.weights])
        draws = draws[np.isfinite(draws)]
        if draws.size == 0:
            return statistic(self.one), (float("nan"), float("nan"))
        low, high = np.percentile(draws, [2.5, 97.5])
        return statistic(self.one), (float(low), float(high))


def ratio(top: FloatArray, bottom: FloatArray, w: Weights) -> float:
    total = float((bottom * w).sum())
    return float((top * w).sum()) / total if total else float("nan")


def tally(rows: list[tuple[int, int, float]], shape: tuple[int, int]) -> tuple[FloatArray, FloatArray]:
    """Sum and count of a value per turbine and quarter."""
    top, bottom = np.zeros(shape), np.zeros(shape)
    for turbine, quarter, value in rows:
        top[turbine, quarter] += value
        bottom[turbine, quarter] += 1
    return top, bottom


def check_committed(paths: list[Path]) -> None:
    """These files must be in git as they stand: `git_dirty` alone does not notice an untracked one."""
    for path in paths:
        tracked = subprocess.run(
            ["git", "ls-files", "--error-unmatch", str(path)], cwd=path.parent, capture_output=True
        )
        changed = subprocess.run(["git", "diff", "--quiet", "HEAD", "--", str(path)], cwd=path.parent)
        if tracked.returncode or changed.returncode:
            raise RuntimeError(f"commit {path.name} first")


def run_hot_exam(plan: HotPlan, out_root: Path, rehearse: bool, started: datetime | None = None) -> Path:
    """`rehearse`: the same path on the development turbines, written to the run folder only."""
    results = resolve(plan.results_dir)
    lock = results / f"{plan.name}.lock"
    if not rehearse and lock.exists():
        raise RuntimeError(f"{lock} exists: the held-out turbines were already read. The test is spent.")
    check_committed([resolve(plan.frozen)])
    frozen = HotFrozen.model_validate_json(resolve(plan.frozen).read_text())
    run = Run.start(f"{plan.name}-rehearsal" if rehearse else plan.name, out_root, started)
    if run.git["git_dirty"]:
        raise RuntimeError("commit first: the exam runs once and must record the code it ran")
    names = plan.development if rehearse else plan.heldout
    if not rehearse:
        lock.write_text(json.dumps({"run_id": run.run_id, **run.git}, indent=2) + "\n")

    raw, processed = resolve(plan.raw), resolve(plan.processed)
    group = read_group(plan, names, EXAM_TO)
    farm = group.farm
    train = slice(0, farm.row(TUNE_FROM))
    first = farm.row(TUNE_TO)
    months = month_starts(TUNE_FROM, EXAM_TO)
    everyone = sorted([*plan.development, *plan.heldout])
    real = component_stops(
        group.stops,
        alarm_log(processed, names, range(START.year, EXAM_TO.year + 1)),
        names,
        downtime(raw, everyone, START, EXAM_TO + RUN_UP * STEP),
    )
    pairs = match_run_ups(real, group, first)
    log.info(
        "%d long stops, %d could be a component fault, %d matched", len(group.stops), len(real), len(pairs)
    )
    copies = draw_copies(farm, group.targets, first)
    results_of: dict[str, ArmResult] = {}

    def keep(name: str, arm: ArmScores) -> None:
        results_of[name] = judge(arm, copies, group.reset, frozen.k[name])
        log.info("arm %s scored", name)

    keep("A", pca_arm(farm, group.targets, copies, train, _pca(plan)))
    for name, arm in static_arms(group.inputs, copies, train).items():
        keep(name, arm)
    keep("D", relearning_arm(group.inputs, copies, train, months, None))
    keep("E", relearning_arm(group.inputs, copies, train, months, frozen.budget))

    report = summarise(plan, frozen, group, first, copies, results_of, pairs)
    report |= {"run_id": run.run_id, **run.git, "turbines": names, "component_stops": len(real)}
    text, markdown = json.dumps(report, indent=1) + "\n", render(report)
    targets = [(run.out, "report")] if rehearse else [(run.out, "report"), (results, plan.name)]
    for folder, stem in targets:
        (folder / f"{stem}.json").write_text(text)
        (folder / f"{stem}.md").write_text(markdown)
    return run.out


def summarise(
    plan: HotPlan,
    frozen: HotFrozen,
    group: Group,
    first: int,
    copies: list[Copy],
    results: dict[str, ArmResult],
    pairs: list[Pair],
) -> dict[str, object]:
    rows, turbines = group.healthy.shape
    stamps = [START + int(r) * STEP for r in range(first, rows, DAY)]
    of_day = np.array([(s.year - TUNE_TO.year) * 4 + (s.month - 1) // 3 for s in stamps])
    quarter = np.repeat(of_day, DAY)[: rows - first]
    quarters = int(quarter.max()) + 1
    shape = (turbines, quarters)
    boot = Bootstrap(turbines, quarters)
    healthy = group.healthy[first:]

    def per_cell(mask: BoolArray) -> FloatArray:
        return np.stack([np.bincount(quarter, mask[:, i], minlength=quarters) for i in range(turbines)])

    time = per_cell(healthy)
    # A share counts only time the arm could score; how much that is, is reported as coverage.
    counted = {n: healthy & r.scored[first:] for n, r in results.items()}
    scored = {n: per_cell(c) for n, c in counted.items()}
    alarmed = {n: per_cell(r.alarm[first:] & counted[n]) for n, r in results.items()}
    ramps = {
        n: tally(
            [
                (c.turbine, int(quarter[c.start - first]), float(d is not None))
                for c, d in zip(copies, r.caught_after_days, strict=True)
            ],
            shape,
        )
        for n, r in results.items()
    }
    aged_quarter = (AGED_FROM.year - TUNE_TO.year) * 4
    young, aged = np.zeros(shape), np.zeros(shape)
    young[:, :4], aged[:, aged_quarter:] = 1, 1

    def caught(n: str) -> Callable[[Weights], float]:
        return lambda w: ratio(*ramps[n], w)

    def share(n: str, only: FloatArray | None = None) -> Callable[[Weights], float]:
        mask = np.ones(shape) if only is None else only
        return lambda w: ratio(alarmed[n] * mask, scored[n] * mask, w)

    def difference(
        a: Callable[[Weights], float], b: Callable[[Weights], float]
    ) -> Callable[[Weights], float]:
        return lambda w: a(w) - b(w)

    def on_during(n: str, turbine: int, pair: Pair) -> float:
        return float(results[n].alarm[pair.start : pair.stop, turbine].any())

    def run_ups(n: str) -> tuple[FloatArray, FloatArray]:
        return tally(
            [
                (
                    p.turbine,
                    int(quarter[p.start - first]),
                    on_during(n, p.turbine, p) - on_during(n, p.twin, p),
                )
                for p in pairs
            ],
            shape,
        )

    claims: list[dict[str, object]] = []

    def claim(
        compared: str,
        text: str,
        statistic: Callable[[Weights], float],
        above: float | None,
        below: float | None,
    ) -> bool:
        value, (low, high) = boot.interval(statistic)
        fair = all(frozen.k_met[n] for n in compared)  # an arm with no line within budget proves nothing
        holds = fair and (above is None or low > above) and (below is None or high < below)
        claims.append({"text": text, "value": value, "ci95": (low, high), "holds": holds})
        return holds

    primary = [
        claim("CB", "C catches more added faults than B", difference(caught("C"), caught("B")), 0.0, None),
        claim(
            "CB",
            "C's alarm share is at most 1 point above B's",
            difference(share("C"), share("B")),
            None,
            MARGIN,
        ),
    ]
    claim("AB", "B catches more added faults than A", difference(caught("B"), caught("A")), 0.0, None)
    claim(
        "AB", "B's alarm share is at most 1 point above A's", difference(share("B"), share("A")), None, MARGIN
    )
    claim("A", "A's alarm share grew after 2018", difference(share("A", aged), share("A", young)), 0.0, None)
    claim("CE", "E's alarm share is below C's", difference(share("E"), share("C")), None, 0.0)
    claim(
        "DE",
        "E catches more added faults than D, by alarm or notice",
        difference(caught("E"), caught("D")),
        0.0,
        None,
    )
    gap = run_ups("C")
    claim("C", "C alarms before real stops more than on healthy twins", lambda w: ratio(*gap, w), 0.0, None)

    months = float(time.sum()) / DAY / 30
    arms: dict[str, object] = {}
    for n, r in results.items():
        value, ci = boot.interval(share(n))
        hit, hit_ci = boot.interval(caught(n))
        starts = sum(
            int(group.healthy[a + first, i]) for i in range(turbines) for a, _ in runs(r.alarm[first:, i])
        )
        days = [d for d in r.caught_after_days if d is not None]
        arms[n] = {
            "alarm_share": value,
            "alarm_share_ci95": ci,
            "alarm_starts_per_30_days": starts / months,
            "notices_per_30_days": sum(row >= first for _, row in r.notices) / months,
            "coverage": float(scored[n].sum() / time.sum()),
            "added_faults_caught": len(days),
            "caught_by_alarm_alone": sum(r.caught_by_alarm),
            "caught_share": hit,
            "caught_ci95": hit_ci,
            "caught_by_size": {
                str(s): sum(
                    d is not None and c.size == s for c, d in zip(copies, r.caught_after_days, strict=True)
                )
                for s in SIZES
            },
            "median_days_to_catch": float(np.median(days)) if days else None,
            "run_ups_alarmed": sum(int(on_during(n, p.turbine, p)) for p in pairs),
            "twins_alarmed": sum(int(on_during(n, p.twin, p)) for p in pairs),
        }
    return {
        "plan": plan.model_dump(mode="json"),
        "tuning": {
            "run_id": frozen.source_run_id,
            "git_sha": frozen.git_sha,
            "k": frozen.k,
            "within_budget": frozen.k_met,
            "alarm_share": frozen.alarm_share,
            "guard_budget": frozen.budget,
            "notices_per_turbine_year": frozen.notices_per_turbine_year,
        },
        "arms": arms,
        "added_faults": len(copies),
        "pairs": len(pairs),
        "healthy_turbine_years": months * 30 / 365,
        "primary_claim_holds": all(primary),
        "claims": claims,
        "copies": [
            {**asdict(c), "days_to_catch": {n: r.caught_after_days[j] for n, r in results.items()}}
            for j, c in enumerate(copies)
        ],
    }


def render(report: dict[str, object]) -> str:
    r = json.loads(json.dumps(report))
    total, pairs = r["added_faults"], r["pairs"]
    until = (EXAM_TO - timedelta(days=1)).date()
    lines = [
        f"# Siblings, temperatures and relearning on real turbines: `{r['run_id']}`",
        "",
        f"Git `{r['git_sha']}`, dirty: {r['git_dirty']}. ADR 0027.",
        "Data: Hill of Towie v2 (RES for TRIG, CC BY 4.0).",
        f"{len(r['turbines'])} turbines ({', '.join(r['turbines'])}), {TUNE_TO.date()} to {until}: "
        f"{r['healthy_turbine_years']:.0f} turbine-years of healthy running time.",
        "",
        f"**The primary claim {'holds' if r['primary_claim_holds'] else 'does not hold'}.**",
        "",
        "| Arm | Line `k` | Healthy time in alarm (95% CI) | Healthy time scored | Alarm starts / 30 days "
        "| Notices / 30 days | Added faults caught (95% CI) | By alarm alone | 5 °C | 10 °C "
        "| Median days to catch | Real run-ups alarmed | Healthy twins alarmed |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for n, a in r["arms"].items():
        (low, high), (c_low, c_high) = a["alarm_share_ci95"], a["caught_ci95"]
        days, size = a["median_days_to_catch"], a["caught_by_size"]
        cells = [
            f"{n}: {MEANING[n]}",
            f"{r['tuning']['k'][n]:.2f}",
            f"{a['alarm_share']:.1%} [{low:.1%}, {high:.1%}]",
            f"{a['coverage']:.0%}",
            f"{a['alarm_starts_per_30_days']:.2f}",
            f"{a['notices_per_30_days']:.2f}",
            f"{a['added_faults_caught']}/{total} ({a['caught_share']:.0%} [{c_low:.0%}, {c_high:.0%}])",
            f"{a['caught_by_alarm_alone']}/{total}",
            f"{size['5.0']}/{total // 2}",
            f"{size['10.0']}/{total // 2}",
            "none" if days is None else f"{days:.0f}",
            f"{a['run_ups_alarmed']}/{pairs}",
            f"{a['twins_alarmed']}/{pairs}",
        ]
        lines.append(f"| {' | '.join(cells)} |")
    tuning = r["tuning"]
    missed = [n for n, ok in tuning["within_budget"].items() if not ok]
    lines += [
        "",
        f"Lines chosen by `{tuning['run_id']}` on {', '.join(r['plan']['development'])} in 2017.",
        f"Over the 1% budget there: {', '.join(missed) or 'none'}. "
        f"Guard budget: {tuning['guard_budget']:.0f} spreads.",
    ]
    lines += ["", "| Claim | Value | 95% CI | Holds |", "|---|---|---|---|"]
    for c in r["claims"]:
        low, high = c["ci95"]
        holds = "yes" if c["holds"] else "no"
        lines.append(f"| {c['text']} | {c['value']:+.3f} | [{low:+.3f}, {high:+.3f}] | {holds} |")
    return "\n".join(lines) + "\n"
