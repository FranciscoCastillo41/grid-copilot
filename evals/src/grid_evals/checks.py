"""ADR 0029: control checks per documented relationship, against PCA on every labelled HAI release.

`run_checks_develop` fits the checks on two releases whose attacks were already known, chooses the one alarm
line and the hold time on both together, and writes them to a frozen file. `run_checks_exam` retrains on the
exam release, applies the frozen numbers, writes a lock, and only then reads that release's labels, once.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import yaml
from grid_model.config import CheckSetConfig
from grid_model.data import load_split, refuse_unread_release
from grid_model.export import alerts_config as service_config
from grid_model.export import write, write_reference
from grid_model.export_checks import check_reference_rows, check_scorer
from grid_model.models.checks import CheckSet, NormalFile
from grid_model.train import git_state
from pydantic import BaseModel, ConfigDict, Field

from grid_evals.etapr import ranges
from grid_evals.events import BoolArray, FloatArray, Track, track_events
from grid_evals.fusion import alarm, held
from grid_evals.metrics import Paired, Summary, paired, summarise
from grid_evals.pipeline import Fitted, Run, check_committed, fit_all, read_labels, score_splits
from grid_evals.plan import Frozen, file_sha256, resolve

log = logging.getLogger(__name__)

PCA = "pca"
FIRST_SECONDS = 10  # an alarm names the loop of its worst check over this many seconds


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Release(_Strict):
    """One HAI release: its files, its PCA config, and what it calls the tags the checks use."""

    version: str
    root: Path
    train: list[str] = Field(min_length=2)
    test: list[str] = Field(min_length=1)
    pca: Path
    renames: dict[str, str] = Field(default_factory=dict, description="Tag in this release -> name in checks")
    absent: list[str] = Field(
        default_factory=list, description="Tags the checks ask for that this release does not record"
    )


class Goals(_Strict):
    """What counts as a good result on the exam release. All three must hold."""

    caught: int = Field(ge=1, description="At least this many attacks caught")
    false_alarms_per_day: float = Field(gt=0.0, description="At most this many")
    beats_pca: bool = Field(description="The 95% interval of the paired eTaPR F1 difference is above zero")


class ChecksPlan(_Strict):
    name: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    checks: Path
    develop: list[Release] = Field(min_length=1)
    exam: Release
    lines: list[float] = Field(min_length=1, description="Candidate lines, times the largest normal error")
    holds_s: list[int] = Field(
        min_length=1, description="Candidate seconds an alarm stays on after its error"
    )
    max_false_alarms_per_day: float = Field(gt=0.0)
    pca_frozen: Path
    frozen: Path
    attack_loops: Path = Field(description="Which loops each attack tampered with, from the HAI manual")
    goals: Goals
    results_dir: Path
    bootstrap_resamples: int = Field(default=2000, ge=1000)


class ChecksFrozen(_Strict):
    source_run_id: str
    git_sha: str
    checks_sha256: str
    line: float
    hold_s: int


class EventRow(_Strict):
    """One attack, in time order. `named` is the loop the first alarm pointed at."""

    split: str
    start_s: int
    seconds: int
    caught: bool
    pca_caught: bool
    delay_s: int | None
    named: str | None
    check: str | None
    by_hold_only: bool  # caught only because an alarm from before the attack was still on


class Naming(_Strict):
    """Of the caught attacks, how often the first loop named was one that had been tampered with."""

    caught: int
    correct: int
    most_common_loop: str
    most_common_correct: int  # hits of always naming `most_common_loop`


@dataclass(frozen=True)
class Scored:
    """One release: PCA's scores on `tracks`, and per track each check's error over its line."""

    release: Release
    fitted: Fitted
    checks: CheckSet
    tracks: list[Track]
    ratios: list[FloatArray]


@dataclass(frozen=True)
class FittedChecks:
    checks: CheckSet
    tags: list[str]  # as the release names them, in column order
    normal: list[NormalFile]
    manifests: dict[str, str]  # training file -> manifest sha256


def load_checks(path: Path) -> CheckSetConfig:
    return CheckSetConfig.model_validate(yaml.safe_load(path.read_text()))


def fit_checks(config: CheckSetConfig, release: Release) -> FittedChecks:
    """Fit the checks on the release's normal files."""
    root = resolve(release.root)
    normal: list[NormalFile] = []
    tags: list[str] = []
    manifests: dict[str, str] = {}
    for name in release.train:
        split = load_split(root, name, release.version, labels=False)
        manifests[name] = split.manifest_sha256
        if tags and split.tags != tags:
            raise ValueError(f"{name}: tags differ from {release.train[0]}")
        tags = split.tags
        normal += [NormalFile(name, seg.values) for seg in split.segments]
    missing = [t for t in release.renames if t not in tags]
    if missing:
        raise ValueError(f"HAI {release.version} has no tag {missing}")
    checks = CheckSet(config, [release.renames.get(t, t) for t in tags])
    if checks.missing != sorted(release.absent):
        raise ValueError(f"HAI {release.version} lacks {checks.missing}, the plan says {release.absent}")
    checks.fit(normal)
    log.info("HAI %s: %d checks, skipped %s", release.version, len(checks.names), checks.skipped)
    return FittedChecks(checks, tags, normal, manifests)


def score_release(config: CheckSetConfig, release: Release, splits: list[str]) -> Scored:
    """Fit on the release's normal files and score `splits` without reading their labels."""
    fitted = fit_all({PCA: release.pca}, release.root, release.version)
    tracks = score_splits(fitted, release.root, release.version, splits)
    trained = fit_checks(config, release)
    ratios: list[FloatArray] = []
    for name in splits:
        split = load_split(resolve(release.root), name, release.version, labels=False)
        if split.tags != trained.tags:
            raise ValueError(f"{name}: tags differ from {release.train[-1]}")
        ratios += [trained.checks.ratios(seg.values) for seg in split.segments]
    return Scored(release, fitted, trained.checks, tracks, ratios)


def with_labels(scored: Scored) -> Scored:
    tracks = read_labels(scored.release.root, scored.release.version, scored.tracks)
    return Scored(scored.release, scored.fitted, scored.checks, tracks, scored.ratios)


def check_alarms(ratios: list[FloatArray], line: float, hold_s: int) -> list[BoolArray]:
    """On while any check is over the line, and for `hold_s` seconds after."""
    return [held(r.max(axis=1) > line, hold_s) for r in ratios]


def choose(piles: list[Scored], plan: ChecksPlan) -> tuple[float, int, list[dict[str, float]]]:
    """The line and hold with the best mean eTaPR F1, inside the false-alarm budget on every release."""
    rows: list[dict[str, float]] = []
    for line in plan.lines:
        for hold_s in plan.holds_s:
            results = [summarise(p.tracks, check_alarms(p.ratios, line, hold_s), resamples=1) for p in piles]
            rows.append(
                {
                    "line": line,
                    "hold_s": hold_s,
                    "f1": float(np.mean([r.etapr_f1.value or 0.0 for r in results])),
                    "caught": sum(r.events_caught for r in results),
                    "worst_false_alarms_per_day": max(r.false_alarms_per_day.value or 0.0 for r in results),
                }
            )
    allowed = [r for r in rows if r["worst_false_alarms_per_day"] <= plan.max_false_alarms_per_day]
    if not allowed:
        raise ValueError("no candidate line stays inside the false-alarm budget")
    best = max(allowed, key=lambda r: (r["f1"], r["line"]))
    return best["line"], int(best["hold_s"]), rows


def event_rows(scored: Scored, alarms: list[BoolArray], pca: list[BoolArray], line: float) -> list[EventRow]:
    rows: list[EventRow] = []
    for track, ratio, mask, other in zip(scored.tracks, scored.ratios, alarms, pca, strict=True):
        if track.labels is None:
            raise ValueError(f"{track.split}: events need labels")
        events = track_events(track, mask)
        for i, (first, last) in enumerate(ranges(track.labels == 1).tolist()):
            caught = bool(events.caught[i])
            top = None
            if caught:
                t = first + int(events.delay_s[i])
                top = int(ratio[t : min(t + FIRST_SECONDS, last + 1)].max(axis=0).argmax())
            rows.append(
                EventRow(
                    split=track.split,
                    start_s=first,
                    seconds=last - first + 1,
                    caught=caught,
                    pca_caught=bool(other[first : last + 1].any()),
                    delay_s=int(events.delay_s[i]) if caught else None,
                    named=None if top is None else scored.checks.loops[top],
                    check=None if top is None else scored.checks.names[top],
                    by_hold_only=caught and not bool((ratio[first : last + 1] > line).any()),
                )
            )
    return rows


def naming(rows: list[EventRow], loops: list[list[str]]) -> Naming:
    """`loops`: the tampered loops of every attack, in time order, as the manual lists them."""
    if len(rows) != len(loops):
        raise ValueError(f"{len(rows)} attacks in the labels, {len(loops)} in the manual's list")
    pairs = [(r.named, truth) for r, truth in zip(rows, loops, strict=True) if r.caught]
    counts = {loop: sum(loop in truth for _, truth in pairs) for _, t in pairs for loop in t}
    common = max(sorted(counts), key=lambda loop: counts[loop]) if counts else ""
    return Naming(
        caught=len(pairs),
        correct=sum(named in truth for named, truth in pairs),
        most_common_loop=common,
        most_common_correct=counts.get(common, 0),
    )


class ReleaseResult(_Strict):
    version: str
    checks: Summary
    pca: Summary
    difference: Paired
    events: list[EventRow]
    naming: Naming | None
    fitted: dict[str, object]


def all_alarms(
    scored: Scored, line: float, hold_s: int, plan: ChecksPlan
) -> tuple[list[BoolArray], list[BoolArray]]:
    """Per track, the checks' alarms and PCA's by its own frozen rule. Needs no labels."""
    rule = Frozen.model_validate_json(resolve(plan.pca_frozen).read_text()).choices[PCA].rule
    pca = [alarm(rule, t, scored.fitted.anchors) for t in scored.tracks]
    return check_alarms(scored.ratios, line, hold_s), pca


def load_loops(plan: ChecksPlan, version: str) -> list[list[str]] | None:
    return yaml.safe_load(resolve(plan.attack_loops).read_text()).get(version)


def evaluate(
    scored: Scored,
    line: float,
    alarms: tuple[list[BoolArray], list[BoolArray]],
    loops: list[list[str]] | None,
    n: int,
) -> ReleaseResult:
    ours, pca = alarms
    rows = event_rows(scored, ours, pca, line)
    return ReleaseResult(
        version=scored.release.version,
        checks=summarise(scored.tracks, ours, [r.max(axis=1) for r in scored.ratios], n),
        pca=summarise(scored.tracks, pca, [t.scores[PCA] for t in scored.tracks], n),
        difference=paired(scored.tracks, ours, pca, n),
        events=rows,
        naming=naming(rows, loops) if loops else None,
        fitted=scored.checks.describe(),
    )


def goals_met(result: ReleaseResult, goals: Goals) -> dict[str, bool]:
    low = result.difference.etapr_f1.lo
    return {
        f"caught at least {goals.caught}": result.checks.events_caught >= goals.caught,
        f"at most {goals.false_alarms_per_day:g} false alarms a day": (
            (result.checks.false_alarms_per_day.value or 0.0) <= goals.false_alarms_per_day
        ),
        "clearly beats PCA on eTaPR F1": (low is not None and low > 0.0) or not goals.beats_pca,
    }


def _table(result: ReleaseResult) -> list[str]:
    def row(name: str, s: Summary) -> str:
        f1, fa, delay = s.etapr_f1, s.false_alarms_per_day, s.median_ttd_s.value
        share = s.normal_time_in_alarm
        return (
            f"| {name} | {s.events_caught}/{s.events} | {fa.value:.2f} [{fa.lo:.2f}, {fa.hi:.2f}] "
            f"| {'-' if share is None else f'{share:.1%}'} "
            f"| {'-' if delay is None else f'{delay:.0f} s'} | {f1.value:.3f} [{f1.lo:.3f}, {f1.hi:.3f}] |"
        )

    f1 = result.difference.etapr_f1
    lines = [
        "| Detector | Caught | False alarms/day | Normal time in alarm | Median delay | eTaPR F1 |",
        "|---|---|---|---|---|---|",
        row("Control checks", result.checks),
        row("PCA", result.pca),
        "",
        f"Paired difference in eTaPR F1: {f1.value:+.3f} [{f1.lo:+.3f}, {f1.hi:+.3f}].",
    ]
    held_only = sum(e.by_hold_only for e in result.events)
    lines += ["", f"Caught only by an alarm still held from before the attack: {held_only}."]
    if result.naming:
        n = result.naming
        lines += [
            "",
            f"First loop named was one that had been tampered with: {n.correct}/{n.caught} caught attacks "
            f"(always naming {n.most_common_loop}: {n.most_common_correct}/{n.caught}).",
        ]
    return lines


def _events_table(result: ReleaseResult) -> list[str]:
    lines = [
        "| # | File | Start (s) | Length (s) | PCA | Checks | Delay (s) | Named loop | Check |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for i, e in enumerate(result.events, 1):
        lines.append(
            f"| {i} | {e.split} | {e.start_s} | {e.seconds} | {'caught' if e.pca_caught else 'missed'} "
            f"| {'caught' if e.caught else 'missed'} | {'-' if e.delay_s is None else e.delay_s} "
            f"| {e.named or '-'} | {e.check or '-'} |"
        )
    return lines


def _write(report: dict[str, object], markdown: list[str], targets: list[tuple[Path, str]]) -> None:
    text = json.dumps(report, indent=2, default=str) + "\n"
    for directory, stem in targets:
        (directory / f"{stem}.json").write_text(text)
        (directory / f"{stem}.md").write_text("\n".join(markdown) + "\n")


def run_checks_develop(plan: ChecksPlan, out_root: Path, started: datetime | None = None) -> Path:
    """Choose the line and hold on the development releases and write the frozen file."""
    for release in plan.develop:
        refuse_unread_release(release.version)
    run = Run.start(f"{plan.name}-develop", out_root, started)
    config = load_checks(resolve(plan.checks))
    piles = [with_labels(score_release(config, r, r.test)) for r in plan.develop]
    line, hold_s, grid = choose(piles, plan)
    frozen = ChecksFrozen(
        source_run_id=run.run_id,
        git_sha=run.git["git_sha"],
        checks_sha256=file_sha256(resolve(plan.checks)),
        line=line,
        hold_s=hold_s,
    )
    resolve(plan.frozen).write_text(frozen.model_dump_json(indent=2) + "\n")
    results = [
        evaluate(
            p,
            line,
            all_alarms(p, line, hold_s, plan),
            load_loops(plan, p.release.version),
            plan.bootstrap_resamples,
        )
        for p in piles
    ]
    report: dict[str, object] = {
        "run_id": run.run_id,
        "kind": "development (tuned on these attacks)",
        **run.git,
        "plan": plan.model_dump(mode="json"),
        "frozen": frozen.model_dump(),
        "grid": grid,
        "releases": [r.model_dump() for r in results],
    }
    markdown = [
        f"# Control checks, development run `{run.run_id}`",
        "",
        "ADR 0029. **These attacks were used to design and tune the checks**, so the numbers flatter them. "
        f"PCA's line was not tuned on 22.04. Line {line:g} x the largest normal error, held {hold_s} s.",
    ]
    for r in results:
        markdown += ["", f"## HAI {r.version}", "", *_table(r)]
    _write(report, markdown, [(run.out, "report"), (resolve(plan.results_dir), f"{plan.name}-develop")])
    return run.out


def run_checks_exam(
    plan: ChecksPlan, out_root: Path, rehearse: bool, started: datetime | None = None
) -> Path:
    """`rehearse`: the same path on the first development release, written to the run folder only."""
    release = plan.develop[0] if rehearse else plan.exam
    results = resolve(plan.results_dir)
    lock = results / f"{plan.name}-{release.version}-checks.lock"
    if rehearse:
        refuse_unread_release(release.version)
    else:
        # As in `run_exam`: labels are spent for the whole release, whatever the plan is called.
        for spent in results.glob(f"*-{release.version}-*.lock"):
            raise RuntimeError(f"{spent} exists: the exam labels were already read. The exam is spent.")
    check_committed([resolve(p) for p in (plan.frozen, plan.checks, plan.pca_frozen, release.pca)])
    frozen = ChecksFrozen.model_validate_json(resolve(plan.frozen).read_text())
    if frozen.checks_sha256 != file_sha256(resolve(plan.checks)):
        raise RuntimeError(f"{plan.checks} changed after {plan.frozen} was written")
    run = Run.start(f"{plan.name}-rehearsal" if rehearse else plan.name, out_root, started)
    if run.git["git_dirty"] is not False:  # None: git could not be read
        raise RuntimeError("commit first: the exam runs once and must record the code it ran")
    scored = score_release(load_checks(resolve(plan.checks)), release, release.test)
    # Everything that needs no labels is done and saved first, so a crash after the lock loses no evidence.
    alarms = all_alarms(scored, frozen.line, frozen.hold_s, plan)
    loops = load_loops(plan, release.version)
    saved = {
        f"{kind}_{i}": value
        for i, columns in enumerate(zip(scored.ratios, *alarms, strict=True))
        for kind, value in zip(("ratios", "checks", "pca"), columns, strict=True)
    }
    np.savez_compressed(run.out / "alarms.npz", allow_pickle=False, **saved)
    if not rehearse:
        opened = {
            "run_id": run.run_id,
            "labels_read_at": datetime.now(UTC).isoformat(),
            "alarms_sha256": file_sha256(run.out / "alarms.npz"),
            **run.git,
        }
        with lock.open("x") as f:
            f.write(json.dumps(opened, indent=2) + "\n")
    result = evaluate(with_labels(scored), frozen.line, alarms, loops, plan.bootstrap_resamples)
    goals = goals_met(result, plan.goals)
    report: dict[str, object] = {
        "run_id": run.run_id,
        "kind": "rehearsal on development data" if rehearse else "exam",
        **run.git,
        "plan": plan.model_dump(mode="json"),
        "frozen": frozen.model_dump(),
        "goals": goals,
        "result": result.model_dump(),
    }
    markdown = [
        f"# Control checks on HAI {release.version}, `{run.run_id}`",
        "",
        f"ADR 0029{', rehearsal on development data' if rehearse else ''}. "
        f"Line {frozen.line:g} x the largest normal error, held {frozen.hold_s} s, "
        f"both frozen by `{frozen.source_run_id}`.",
        "",
        *_table(result),
        "",
        "## Goals set before the run",
        "",
        *[f"- {'Met' if ok else 'Not met'}: {goal}." for goal, ok in goals.items()],
        "",
        "## Every attack",
        "",
        *_events_table(result),
    ]
    _write(report, markdown, [(run.out, "report"), *([] if rehearse else [(results, plan.name)])])
    return run.out


def run_checks_naming(plan: ChecksPlan) -> Naming:
    """Score the loops the exam already named, once the manual's attack list is written down."""
    report = json.loads((resolve(plan.results_dir) / f"{plan.name}.json").read_text())
    rows = [EventRow.model_validate(e) for e in report["result"]["events"]]
    loops = load_loops(plan, plan.exam.version)
    if loops is None:
        raise ValueError(f"{plan.attack_loops} has no list for HAI {plan.exam.version}")
    return naming(rows, loops)


def export_checks(
    plan: ChecksPlan, version: str, out: Path, reference: str | None, alerts_config: Path | None
) -> str:
    """ADR 0030: the checks of one release as the file the alert service loads. No label is read.

    `reference`: also write this split's scores for `alerts parity`. `alerts_config`: and a service config
    that replays it. Returns the artifact's sha256.
    """
    if reference is not None:
        refuse_unread_release(version)
    frozen = ChecksFrozen.model_validate_json(resolve(plan.frozen).read_text())
    if frozen.checks_sha256 != file_sha256(resolve(plan.checks)):
        raise RuntimeError(f"{plan.checks} changed after {plan.frozen} was written")
    releases = {r.version: r for r in (*plan.develop, plan.exam)}
    release = releases[version]
    trained = fit_checks(load_checks(resolve(plan.checks)), release)
    provenance: dict[str, object] = {
        "dataset_version": version,
        "checks_sha256": frozen.checks_sha256,
        "frozen_source_run_id": frozen.source_run_id,
        "train_manifests": trained.manifests,
        **git_state(),
    }
    artifact = check_scorer(trained.checks, trained.tags, [f.values for f in trained.normal], provenance)
    sha = write(artifact, out)
    if reference is not None:
        split = load_split(resolve(release.root), reference, version, labels=False)
        rows = check_reference_rows(trained.checks, split, frozen.line)
        write_reference(rows, out.with_name(f"{out.stem}.{reference}_reference.csv"))
        if alerts_config is not None:
            config = service_config(
                version, out, sha, resolve(plan.frozen), resolve(release.root) / reference
            )
            alerts_config.write_text(json.dumps(config, indent=1) + "\n")
    return sha
