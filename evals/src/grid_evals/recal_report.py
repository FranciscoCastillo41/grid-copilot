"""Markdown for the ADR 0012 recalibration study (the JSON report is the source of truth)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from grid_evals.calibrate import Choice
from grid_evals.report import describe, pile_table

HEADLINE = "pca"
SCORECARD_START = "<!-- recal:start -->"
SCORECARD_END = "<!-- recal:end -->"
SCORECARD_POINTS = ("n=all", "n=3", "n=1", "n=0 FA feedback", "n=0 site anchor", "n=0 exam rule")


def _ci(x: dict[str, Any], fmt: str = "{:.2f}") -> str:
    if x["value"] is None:
        return "-"
    if x["lo"] is None:
        return fmt.format(x["value"])
    return f"{fmt.format(x['value'])} [{fmt.format(x['lo'])}, {fmt.format(x['hi'])}]"


def _rule(choice: dict[str, Any]) -> str:
    c = Choice.model_validate(choice)
    return describe(c.rule) + ("" if c.feasible else " (over the FA budget on calibration data)")


def _fold_cell(entry: dict[str, Any], fold: str) -> str:
    f = entry["folds"].get(fold)
    if f is None:
        return "-"
    s = f["summary"][HEADLINE]
    fa = s["false_alarms_per_day"]["value"]
    return f"{s['etapr_f1']['value']:.3f} ({s['events_caught']}/{s['events']}, {fa:.2f}/d)"


def learning_curve(report: dict[str, Any]) -> list[str]:
    a, b = report["folds"]["A"], report["folds"]["B"]
    lines = [
        f"| Point | Attacks used A / B | Fold A ({a['calibrate']} → {a['evaluate']}) F1 (caught, FA/d) "
        f"| Fold B ({b['calibrate']} → {b['evaluate']}) | **Pooled eTaPR F1** [95% CI] | Caught "
        "| FA/day [95% CI] "
        "| Median TTD s | Rule A / rule B |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for label, entry in report["points"].items():
        used = " / ".join(
            str(entry["folds"][f]["attacks_used"]) if f in entry["folds"] else "-" for f in "AB"
        )
        rules = " / ".join(
            _rule(entry["folds"][f]["choices"][HEADLINE]) if f in entry["folds"] else "-" for f in "AB"
        )
        p = entry["pooled"]
        if p is None:
            pooled = ["-", "-", "-", "-"]
        else:
            s = p[HEADLINE]
            pooled = [
                f"**{_ci(s['etapr_f1'], '{:.3f}')}**",
                f"{s['events_caught']}/{s['events']}",
                _ci(s["false_alarms_per_day"]),
                _ci(s["median_ttd_s"], "{:.0f}"),
            ]
        lines.append(
            f"| {label} | {used} | {_fold_cell(entry, 'A')} | {_fold_cell(entry, 'B')} | "
            + " | ".join(pooled)
            + f" | {rules} |"
        )
    return lines


def _counts(table: dict[str, list[int]]) -> list[str]:
    lines = ["| Group | Caught / attacks |", "|---|---|"]
    lines += [f"| {k} | {c}/{n} |" for k, (c, n) in sorted(table.items())]
    return lines


def diagnosis_section(d: dict[str, Any]) -> list[str]:
    tags = d["tags"]
    files = list(next(iter(d["auroc"].values())))
    lines = [
        "## Shift diagnosis (after scoring; nothing here was used to choose)",
        "",
        f"**Tags.** {tags['reference_tags']} in the frozen version, {tags['new_tags']} in this one, "
        f"{tags['shared_tags']} shared. "
        f"Added: {', '.join(tags['added']) or 'none'}. Removed: {', '.join(tags['removed']) or 'none'}. "
        f"Constant on this version's train data (dropped by every detector): "
        f"{len(tags['constant_in_new_train'])} (frozen version: {len(tags['constant_in_reference_train'])}).",
        "",
        "**Does each detector's own 1 FA/day line still hold on test normal time?** "
        "False alarms/day at k = 1:",
        "",
        "| Detector | Train tail | " + " | ".join(files) + " | AUROC " + " | AUROC ".join(files) + " |",
        "|---" * (2 + 2 * len(files)) + "|",
    ]
    for det, row in d["anchor_fa_per_day"].items():
        au = d["auroc"][det]
        lines.append(
            f"| {det} | {row['train_tail']:.2f} | "
            + " | ".join(f"{row[f]:.2f}" for f in files)
            + " | "
            + " | ".join("-" if au[f] is None else f"{au[f]:.3f}" for f in files)
            + " |"
        )
    lines += [
        "",
        f"**Most shifted tags** ({d['tag_shift_detector']} inputs): mean on test normal time minus mean "
        "on the "
        "train tail, in train-fit standard deviations.",
        "",
        "| Tag | Shift (sd) |",
        "|---|---|",
        *[f"| {r['tag']} | {r['shift_sd']:+.2f} |" for r in d["tag_shift"]],
        "",
        "**Attack mix** (headline rule, cross-fitted). Process is *inferred* from the attack's most "
        "deviating tag "
        "(23.05 labels carry no per-process columns).",
        "",
        *_counts(d["caught_by_inferred_process"]),
        "",
        *_counts(d["caught_by_duration"]),
        "",
        "<details><summary>Every attack</summary>",
        "",
        "| File | Start (UTC) | Duration s | Caught | Delay s | Most deviating tag (sd) |",
        "|---|---|---|---|---|---|",
        *[
            f"| {e['file']} | {e['start']} | {e['duration_s']} | {'yes' if e['caught'] else 'no'} "
            f"| {'-' if e['delay_s'] is None else e['delay_s']} "
            f"| {e['top_tag']} ({e['top_tag_shift_sd']:.1f}) |"
            for e in d["events"]
        ],
        "",
        "</details>",
    ]
    return lines


def render_recal(report: dict[str, Any]) -> str:
    points = report["points"]
    lines = [
        f"# Recalibration study `{report['run_id']}`",
        "",
        f"**{report['dataset_version']} recalibrated (not the exam).** Protocol "
        "[ADR 0012](../../docs/adr/0012-per-site-recalibration-study.md). The ADR 0009 exam "
        "result stands as reported; this study asks whether re-choosing the alarm line per site recovers it.",
        "",
        f"HAI {report['dataset_version']} * git `{report['git_sha'][:7]}`"
        f"{' (dirty)' if report['git_dirty'] else ''} * base parameters sha256 "
        f"`{report['base_params_sha256'][:12]}` * files {report['file_gap_s']} s apart.",
        "",
        "Each fold calibrates on one file and is scored on the other. *Pooled* is cross-fitted: "
        "both evaluation "
        "files together, each scored by the rule its partner file chose. Small-n points are one draw each "
        "(the first n attacks in time).",
        "",
        f"## Learning curve: {HEADLINE.upper()} (pre-declared headline)",
        "",
        *learning_curve(report),
        "",
    ]
    for label in ("n=all", "n=0 FA feedback", "n=0 site anchor", "n=0 exam rule"):
        if label in points and points[label]["pooled"] is not None:
            lines += [
                f"## All candidates, {label}, cross-fitted",
                "",
                *pile_table(points[label]["pooled"]),
                "",
            ]
    lines += ["## In-sample ceiling (calibrate and score on the same file; an upper bound, not a result)", ""]
    for f, pile in report["ceiling"].items():
        lines += [f"### {f}", "", *pile_table(pile), ""]
    lines += [*diagnosis_section(report["diagnosis"]), ""]
    lines += [
        "## Per-site parameters (Phase 4)",
        "",
        "Same schema as `frozen.json` plus `site_id`, `anchors`, `base_params_sha256` and `calibration`:",
        "",
        *[f"- fold {k}: `{v}`" for k, v in report["sites"].items()],
        "",
    ]
    return "\n".join(lines)


def scorecard_block(report: dict[str, Any], link: str) -> str:
    v = report["dataset_version"]
    rows = [
        f"| Point (PCA, cross-fitted, both {v} test files) | Attacks caught | False alarms/day "
        "| Median time to "
        "detect | eTaPR F1 |",
        "|---|---|---|---|---|",
    ]
    for label in SCORECARD_POINTS:
        entry = report["points"].get(label)
        if entry is None or entry["pooled"] is None:
            continue
        s = entry["pooled"][HEADLINE]
        rows.append(
            f"| {v} recalibrated (not the exam), {label} | {s['events_caught']}/{s['events']} "
            f"| {_ci(s['false_alarms_per_day'])} | {_ci(s['median_ttd_s'], '{:.0f}')} s "
            f"| {_ci(s['etapr_f1'], '{:.3f}')} |"
        )
    return "\n".join(
        [
            SCORECARD_START,
            f"## HAI {v} recalibrated (not the exam)",
            "",
            "Follow-up study, [ADR 0012](adr/0012-per-site-recalibration-study.md), "
            f"run `{report['run_id']}`, git `{report['git_sha'][:7]}`, "
            f"report [`evals/{link}`](../evals/{link}). The exam row above is unchanged. "
            f"Each {v} test file calibrates the alarm line and the other file scores it; "
            "`n` is how many labelled "
            "attacks calibration saw. `n=0 exam rule` reproduces the exam rule on the same piles.",
            "",
            *rows,
            SCORECARD_END,
        ]
    )


def update_scorecard(path: Path, report: dict[str, Any], link: str) -> None:
    """Replace the marked block in the scorecard (appending it if absent)."""
    text = path.read_text()
    block = scorecard_block(report, link)
    pattern = re.compile(re.escape(SCORECARD_START) + ".*?" + re.escape(SCORECARD_END), re.DOTALL)
    if pattern.search(text):
        text = pattern.sub(lambda _: block, text)
    else:
        text = text.rstrip("\n") + "\n\n" + block + "\n"
    path.write_text(text)
