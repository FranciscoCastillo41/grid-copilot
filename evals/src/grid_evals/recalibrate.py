"""ADR 0012: per-site recalibration on HAI 23.05. A follow-up study, **not the exam**.

Two whole-file folds: each labelled file calibrates the alarm rules and the other file evaluates them.
A fold's rules are chosen from its calibration file alone (`choose_fold` never sees the evaluation file).
The learning curve gives calibration only the first `n` attacks of its file. The exam lock and exam report
are never read or written.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from grid_evals import calibrate as cal
from grid_evals.diagnose import diagnose
from grid_evals.etapr import ranges
from grid_evals.events import BoolArray, FloatArray, Track, attack_mask
from grid_evals.fusion import (
    CONFIRM,
    TRIPWIRE,
    And,
    Blend,
    Cascade,
    Layered,
    LayeredGated,
    Rule,
    Single,
    alarm,
    blend_anchor,
    rule_score,
)
from grid_evals.metrics import Summary, summarise
from grid_evals.pipeline import (
    FUSIONS,
    SINGLES,
    Fitted,
    check_same_hyperparameters,
    fit_all,
    git_state,
    read_labels,
    record_detectors,
    score_splits,
)
from grid_evals.plan import REPO_ROOT, Frozen, RecalPlan, SiteCalibration, SiteParams, resolve
from grid_evals.recal_report import render_recal, update_scorecard

log = logging.getLogger(__name__)

HEADLINE = "pca"
EXAM_RULE = "n=0 exam rule"
SITE_ANCHOR = "n=0 site anchor"
FA_FEEDBACK = "n=0 FA feedback"
ALL = "n=all"


@dataclass(frozen=True)
class Prefix:
    """The calibration data a site has after its first `events` labelled attacks."""

    tracks: list[Track]
    events: int
    events_in_file: int


def file_events(tracks: list[Track]) -> list[tuple[int, int, int]]:
    """(track index, first, last) of every attack in a file, in time order."""
    starts = [int(t.timestamps[0]) for t in tracks]
    if starts != sorted(set(starts)):
        raise ValueError("a file's tracks must be in time order")
    out = [(i, int(a), int(b)) for i, t in enumerate(tracks) for a, b in ranges(attack_mask(t)).tolist()]
    return sorted(out, key=lambda e: int(tracks[e[0]].timestamps[e[1]]))


def prefix(tracks: list[Track], n: int | None) -> Prefix:
    """The file up to the midpoint of the normal time between attack `n` and attack `n + 1`.

    `n = None` is the whole file. If attack `n + 1` is in a later track, the prefix ends with attack `n`'s
    track.
    """
    events = file_events(tracks)
    if n is None or n >= len(events):
        return Prefix(list(tracks), len(events), len(events))
    if n < 1:
        raise ValueError("a labelled prefix needs at least one attack; n = 0 points use no attack labels")
    ti, _, last = events[n - 1]
    tj, nxt, _ = events[n]
    head = list(tracks[:ti])
    cut = (last + 1 + nxt) // 2 if tj == ti else len(tracks[ti])
    return Prefix([*head, tracks[ti].slice(0, cut)], n, len(events))


def measured(name: str, rule: Rule, cal_tracks: list[Track], fitted: Fitted, budget: float) -> cal.Choice:
    """A rule set without attack labels (n = 0), with its calibration-file score for the record."""
    line = blend_anchor(fitted.tail, rule.w, fitted.anchors) if isinstance(rule, Blend) else None
    p = cal.evaluate(rule, cal_tracks, fitted.tail, fitted.anchors, line)
    return cal.Choice(
        name=name,
        rule=rule,
        blend_line=line,
        val_f1=p.f1,
        val_f1_guarded=p.f1,
        val_false_alarms_per_day=p.fa_day,
        feasible=p.fa_day <= budget,
    )


def site_anchor_rules(frozen: dict[str, cal.Choice]) -> dict[str, Rule]:
    """Every multiplier set to 1: each detector's own 1 FA/day line on this site's train tail."""
    out: dict[str, Rule] = {}
    for name, c in frozen.items():
        match c.rule:
            case Single(detector=d):
                rule: Rule = Single(detector=d, k=1.0)
            case Cascade(window=w):
                rule = Cascade(k_tripwire=1.0, k_confirm=1.0, window=w)
            case And(window=w):
                rule = And(k_tripwire=1.0, k_confirm=1.0, window=w)
            case Blend(w=w):
                rule = Blend(w=w, k=1.0)
            case Layered() | LayeredGated():
                rule = c.rule.model_copy(update={"k": 1.0})
        out[name] = rule
    return out


def _with_main_k(rule: Rule, k: float) -> Rule:
    if isinstance(rule, Cascade | And):
        return rule.model_copy(update={"k_tripwire": k})
    return rule.model_copy(update={"k": k})


def fa_feedback(
    frozen: dict[str, cal.Choice], cal_tracks: list[Track], fitted: Fitted, grid: cal.Grid
) -> dict[str, cal.Choice]:
    """The frozen rule with its main multiplier moved to the lowest grid value whose ±1-step neighbours all
    keep <= budget false alarms/day on the train tail plus the calibration file's normal time. Uses no attack
    labels beyond knowing which alarms were false."""
    ks = grid.ks()
    budget = grid.false_alarm_budget_per_day
    out: dict[str, cal.Choice] = {}
    for name, c in frozen.items():
        line = blend_anchor(fitted.tail, c.rule.w, fitted.anchors) if isinstance(c.rule, Blend) else None
        rules = [_with_main_k(c.rule, float(k)) for k in ks]
        points = [cal.evaluate(r, cal_tracks, fitted.tail, fitted.anchors, line) for r in rules]
        worst = [max(p.fa_day for p in points[max(i - 1, 0) : i + 2]) for i in range(len(points))]
        ok = [i for i, fa in enumerate(worst) if fa <= budget]
        i = ok[0] if ok else len(points) - 1
        out[name] = cal.Choice(
            name=name,
            rule=rules[i],
            blend_line=line,
            val_f1=points[i].f1,
            val_f1_guarded=points[i].f1,
            val_false_alarms_per_day=worst[i],
            feasible=bool(ok),
        )
    return out


def calibrate_labelled(
    cal_tracks: list[Track], fitted: Fitted, frozen: dict[str, cal.Choice], plan: RecalPlan
) -> dict[str, cal.Choice]:
    """ADR 0009 item 5's rule on labelled calibration data, for every candidate the frozen file has."""
    out: dict[str, cal.Choice] = {}
    for name, c in frozen.items():
        match c.rule:
            case Single(detector=d):
                out[name] = cal.calibrate_single(d, cal_tracks, fitted.tail, fitted.anchors, plan.grid)
            case Cascade(window=w) | And(window=w):
                pair_grid = plan.grid.model_copy(update={"k_steps": plan.pair_k_steps, "windows": [w]})
                kind = "cascade" if isinstance(c.rule, Cascade) else "and"
                chosen = cal.calibrate_pair(kind, cal_tracks, fitted.tail, fitted.anchors, pair_grid)
                out[name] = chosen.model_copy(update={"name": name})
            case Blend():
                out[name] = cal.calibrate_blend(cal_tracks, fitted.tail, fitted.anchors, plan.grid)
            case Layered() | LayeredGated():
                # ADR 0012 studies the ADR 0009 frozen file, which has no layered rule.
                raise ValueError(f"{name}: layered rules are outside the ADR 0012 study")
    return out


def choose_fold(
    cal_tracks: list[Track], fitted: Fitted, frozen: dict[str, cal.Choice], plan: RecalPlan
) -> dict[str, tuple[int, dict[str, cal.Choice]]]:
    """Every learning-curve point of one fold: label -> (attacks used, choices).

    Sees the calibration file only."""
    n_events = len(file_events(cal_tracks))
    budget = plan.grid.false_alarm_budget_per_day
    anchor = site_anchor_rules(frozen)
    points: dict[str, tuple[int, dict[str, cal.Choice]]] = {
        EXAM_RULE: (0, frozen),
        SITE_ANCHOR: (0, {k: measured(k, r, cal_tracks, fitted, budget) for k, r in anchor.items()}),
        FA_FEEDBACK: (0, fa_feedback(frozen, cal_tracks, fitted, plan.grid)),
    }
    for n in plan.budgets:
        if n >= n_events:
            continue
        p = prefix(cal_tracks, n)
        log.info("calibrating on the first %d of %d attacks", n, n_events)
        points[f"n={n}"] = (n, calibrate_labelled(p.tracks, fitted, frozen, plan))
    points[ALL] = (n_events, calibrate_labelled(cal_tracks, fitted, frozen, plan))
    return points


def alarms_of(
    choice: cal.Choice, tracks: list[Track], fitted: Fitted
) -> tuple[list[BoolArray], list[FloatArray] | None]:
    rule = choice.rule
    line = blend_anchor(fitted.tail, rule.w, fitted.anchors) if isinstance(rule, Blend) else None
    alarms = [alarm(rule, t, fitted.anchors, line) for t in tracks]
    scores = [rule_score(rule, t, fitted.anchors) for t in tracks]
    return alarms, None if any(s is None for s in scores) else [s for s in scores if s is not None]


def evaluate_set(
    parts: list[tuple[dict[str, cal.Choice], list[Track]]], fitted: Fitted, resamples: int
) -> dict[str, Summary]:
    """Score each candidate on the pooled tracks, each part with its own rule (cross-fitting)."""
    out: dict[str, Summary] = {}
    for name in parts[0][0]:
        tracks: list[Track] = []
        alarms: list[BoolArray] = []
        scores: list[FloatArray] | None = []
        for choices, part in parts:
            a, s = alarms_of(choices[name], part, fitted)
            tracks += part
            alarms += a
            scores = None if s is None or scores is None else scores + s
        out[name] = summarise(tracks, alarms, scores, resamples=resamples)
    return out


def _gap_s(a: list[Track], b: list[Track]) -> int:
    """Seconds between two files' nearest edges (negative if they overlap in time)."""
    a0, a1 = int(a[0].timestamps[0]), int(a[-1].timestamps[-1])
    b0, b1 = int(b[0].timestamps[0]), int(b[-1].timestamps[-1])
    return (max(a0, b0) - min(a1, b1)) // 1000


def _rules(choices: dict[str, cal.Choice]) -> dict[str, Any]:
    return {k: c.model_dump(mode="json") for k, c in choices.items()}


def run_recalibration(plan: RecalPlan, out_root: Path, started: datetime | None = None) -> Path:
    started = started or datetime.now(UTC)
    results = resolve(plan.results_dir)
    if plan.name.endswith("-exam") or any(results.glob(f"{plan.name}-*.lock")):
        raise ValueError(
            f"{plan.name}: that name belongs to an exam; the study must not overwrite exam files"
        )
    frozen = Frozen.model_validate_json(resolve(plan.frozen).read_text())
    if frozen.params_sha256() != plan.expected_params_sha256:
        raise ValueError(f"{plan.frozen}: parameters sha256 {frozen.params_sha256()} != plan")
    check_same_hyperparameters(plan.detectors, plan.reference_detectors)
    git_sha, dirty = git_state()
    run_id = f"{plan.name}-{started.strftime('%Y%m%dT%H%M%SZ')}"
    out = out_root / run_id
    out.mkdir(parents=True, exist_ok=False)

    fitted = fit_all(plan.detectors, plan.data_root, plan.dataset_version)
    choices = {k: v for k, v in frozen.choices.items() if _needs(v.rule) <= fitted.pipelines.keys()}
    scored = {f: score_splits(fitted, plan.data_root, plan.dataset_version, [f]) for f in plan.files}
    gap = _gap_s(scored[plan.files[0]], scored[plan.files[1]])
    if gap < plan.min_gap_s:
        raise ValueError(f"{plan.files}: {gap} s apart, below the {plan.min_gap_s} s purge")

    folds = {"A": (plan.files[0], plan.files[1]), "B": (plan.files[1], plan.files[0])}
    chosen: dict[str, dict[str, tuple[int, dict[str, cal.Choice]]]] = {}
    labelled: dict[str, list[Track]] = {}
    for fold, (cal_file, _) in folds.items():
        # Only the calibration file's labels reach the choice.
        labelled[cal_file] = read_labels(plan.data_root, plan.dataset_version, scored[cal_file])
        chosen[fold] = choose_fold(labelled[cal_file], fitted, choices, plan)

    points: dict[str, Any] = {}
    for label in chosen["A"].keys() | chosen["B"].keys():
        entry: dict[str, Any] = {"folds": {}, "pooled": None}
        parts: list[tuple[dict[str, cal.Choice], list[Track]]] = []
        for fold, (cal_file, eval_file) in folds.items():
            if label not in chosen[fold]:
                continue
            used, rules = chosen[fold][label]
            summary = evaluate_set([(rules, labelled[eval_file])], fitted, plan.bootstrap_resamples)
            entry["folds"][fold] = {
                "calibrate": cal_file,
                "evaluate": eval_file,
                "attacks_used": used,
                "choices": _rules(rules),
                "summary": {k: v.model_dump() for k, v in summary.items()},
            }
            parts.append((rules, labelled[eval_file]))
        if len(parts) == 2:
            pooled = evaluate_set(parts, fitted, plan.bootstrap_resamples)
            entry["pooled"] = {k: v.model_dump() for k, v in pooled.items()}
        points[label] = entry

    # In-sample ceiling: each file scored by the rules chosen on all of its own labels (the n = all choices).
    ceiling = {
        cal_file: {
            k: v.model_dump()
            for k, v in evaluate_set(
                [(chosen[fold][ALL][1], labelled[cal_file])], fitted, plan.bootstrap_resamples
            ).items()
        }
        for fold, (cal_file, _) in folds.items()
    }
    headline = {f: chosen[fold][ALL][1][HEADLINE].rule for fold, (_, f) in folds.items()}
    diagnosis = diagnose(
        fitted,
        labelled,
        headline,
        plan.data_root,
        plan.dataset_version,
        resolve(plan.reference_record),
    )

    sites: dict[str, str] = {}
    sites_dir = resolve(plan.sites_dir)
    sites_dir.mkdir(parents=True, exist_ok=True)
    for fold, (cal_file, _) in folds.items():
        used, rules = chosen[fold][ALL]
        site = SiteParams(
            protocol="ADR 0012",
            source_run_id=run_id,
            git_sha=git_sha,
            dataset_version=plan.dataset_version,
            validation_splits=[cal_file],
            choices=rules,
            best_fusion=cal.best_fusion([rules[k] for k in FUSIONS if k in rules]).name,
            champion=HEADLINE,
            champion_reason="ADR 0012 item 9: champion unchanged from the frozen choice",
            site_id=f"hai-{plan.dataset_version}-{cal_file}",
            base_params_sha256=plan.expected_params_sha256,
            anchors=fitted.anchors,
            calibration=SiteCalibration(
                split=cal_file,
                events_used=used,
                events_in_file=len(file_events(labelled[cal_file])),
                run_id=run_id,
            ),
        )
        path = sites_dir / f"{site.site_id}.json"
        path.write_text(site.model_dump_json(indent=2) + "\n")
        sites[fold] = str(path.relative_to(REPO_ROOT) if path.is_relative_to(REPO_ROOT) else path)

    report: dict[str, Any] = {
        "run_id": run_id,
        "kind": "recalibration (not the exam)",
        "protocol": "ADR 0012",
        "started_at": started.isoformat(),
        "git_sha": git_sha,
        "git_dirty": dirty,
        "dataset_version": plan.dataset_version,
        "plan": plan.model_dump(mode="json"),
        "base_params_sha256": plan.expected_params_sha256,
        "file_gap_s": gap,
        "anchors": fitted.anchors.model_dump(),
        "folds": {k: {"calibrate": a, "evaluate": b} for k, (a, b) in folds.items()},
        "points": dict(sorted(points.items(), key=lambda kv: _order(kv[0]))),
        "ceiling": ceiling,
        "diagnosis": diagnosis,
        "sites": sites,
        "candidates": [c for c in (*SINGLES, *FUSIONS) if c in choices],
        "detectors": record_detectors(fitted, git_sha, dirty),
    }
    text = json.dumps(report, indent=2, default=str) + "\n"
    markdown = render_recal(report)
    results.mkdir(parents=True, exist_ok=True)
    for directory, stem in ((out, "report"), (results, plan.name)):
        (directory / f"{stem}.json").write_text(text)
        (directory / f"{stem}.md").write_text(markdown)
    if plan.scorecard is not None:
        update_scorecard(resolve(plan.scorecard), report, f"{resolve(plan.results_dir).name}/{plan.name}.md")
    return out


def _needs(rule: Rule) -> set[str]:
    """The detectors a rule reads; a frozen rule is studied only if all of them were fitted."""
    return {rule.detector} if isinstance(rule, Single) else {TRIPWIRE, CONFIRM}


def _order(label: str) -> tuple[int, int]:
    fixed = {EXAM_RULE: 0, SITE_ANCHOR: 1, FA_FEEDBACK: 2}
    if label in fixed:
        return (0, fixed[label])
    if label == ALL:
        return (2, 0)
    return (1, int(label.removeprefix("n=")))
