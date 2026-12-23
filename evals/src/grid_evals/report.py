"""Markdown rendering of a run report (the JSON is the source of truth)."""

from __future__ import annotations

from typing import Any

from grid_evals.calibrate import Choice
from grid_evals.fusion import And, Blend, Cascade, Layered, LayeredGated, Rule, Single


def describe(rule: Rule) -> str:
    match rule:
        case Single(detector=d, k=k):
            return f"{d} > {k:.2f}xanchor"
        case Cascade(k_tripwire=kp, k_confirm=kc, window=w):
            return f"PCA > {kp:.2f}xanchor, confirmed by CNN > {kc:.2f}xanchor within {w} s"
        case And(k_tripwire=kp, k_confirm=kc, window=w):
            return f"PCA > {kp:.2f}xanchor AND CNN > {kc:.2f}xanchor, each held {w} s"
        case Blend(w=w, k=k):
            return f"{w:.1f}*z(PCA) + {1 - w:.1f}*z(CNN) > anchor + ln {k:.2f}"
        case Layered(layers=layers, m=m, window=w, k=k):
            return f">= {m} of [{', '.join(layers)}] > {k:.2f}xanchor, each held {w} s"
        case LayeredGated(layers=layers, m=m, window=w, k=k):
            return f">= {m} of [{', '.join(layers)}] > {k:.2f}xanchor within {w} s, and one firing now"


def format_ci(x: dict[str, Any], fmt: str = "{:.2f}") -> str:
    if x["value"] is None:
        return "-"
    if x["lo"] is None:
        return fmt.format(x["value"])
    return f"{fmt.format(x['value'])} [{fmt.format(x['lo'])}, {fmt.format(x['hi'])}]"


def pile_table(pile: dict[str, dict[str, Any]]) -> list[str]:
    lines = [
        "| Candidate | eTaPR F1 [95% CI] | Events caught | False alarms/day [95% CI] | Normal time in alarm "
        "| Median TTD s [95% CI] | p90 TTD s | Post-attack FAs | AUROC |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for name, s in pile.items():
        auroc = "-" if s["auroc"] is None else f"{s['auroc']:.3f}"
        share = s.get("normal_time_in_alarm")
        p90 = "-" if s["p90_ttd_s"] is None else f"{s['p90_ttd_s']:.0f}"
        lines.append(
            f"| {name} | {format_ci(s['etapr_f1'], '{:.3f}')} | {s['events_caught']}/{s['events']} "
            f"| {format_ci(s['false_alarms_per_day'])} | {'-' if share is None else f'{share:.1%}'} "
            f"| {format_ci(s['median_ttd_s'], '{:.0f}')} | {p90} "
            f"| {s['post_attack_false_alarms']} | {auroc} |"
        )
    return lines


def type_table(pile: dict[str, dict[str, Any]]) -> list[str]:
    types = sorted({t for s in pile.values() for t in s["recall_by_type"]})
    if not types or types == ["unknown"]:
        return ["Per-process breakdown: not available (labels carry no per-process columns)."]
    lines = ["| Candidate | " + " | ".join(types) + " |", "|---" * (len(types) + 1) + "|"]
    for name, s in pile.items():
        cells = [
            f"{s['recall_by_type'][t][0]}/{s['recall_by_type'][t][1]}" if t in s["recall_by_type"] else "-"
            for t in types
        ]
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    return lines


def paired_table(rows: dict[str, dict[str, Any]]) -> list[str]:
    lines = [
        "Same bootstrap resamples for both rules; a difference counts only if its 95% CI excludes zero.",
        "",
        "| Candidate | eTaPR F1 minus PCA [95% CI] | FA/day minus PCA [95% CI] | Events caught minus PCA "
        "| Verdict |",
        "|---|---|---|---|---|",
    ]
    for name, r in rows.items():
        lines.append(
            f"| {name} | {format_ci(r['etapr_f1'], '{:+.3f}')} "
            f"| {format_ci(r['false_alarms_per_day'], '{:+.2f}')} "
            f"| {r['events_caught']:+d} | {r['verdict']} |"
        )
    return lines


def render_markdown(report: dict[str, Any], choices: dict[str, Choice]) -> str:
    lines = [
        f"# Eval report `{report['run_id']}`",
        "",
        *([f"> **{report['notice']}**", ""] if report.get("notice") else []),
        f"Kind: {report['kind']} * protocol {report['protocol']} * HAI {report['dataset_version']} * "
        f"git `{report['git_sha'][:7]}`{' (dirty)' if report['git_dirty'] else ''} * "
        f"parameters sha256 `{report['params_sha256'][:12]}`",
        "",
        "## Frozen rules (chosen on labelled validation)",
        "",
        "| Candidate | Rule | Val F1 (guarded) | Val FA/day (worst neighbour) | Budget met |",
        "|---|---|---|---|---|",
    ]
    for name, c in choices.items():
        lines.append(
            f"| {name} | {describe(c.rule)} | {c.val_f1:.3f} ({c.val_f1_guarded:.3f}) "
            f"| {c.val_false_alarms_per_day:.2f} | {'yes' if c.feasible else 'no'} |"
        )
    for pile, results in report["piles"].items():
        lines += ["", f"## {pile.capitalize()} pile", "", *pile_table(results), "", *type_table(results)]
    if any(isinstance(c.rule, Layered | LayeredGated) and c.rule.window > 0 for c in choices.values()):
        lines += [
            "",
            "AUROC of a held vote is that of its unheld statistic (m-th largest layer score / anchor), "
            "not of the held alarm itself.",
        ]
    for pile, rows in (report.get("comparisons") or {}).items():
        if rows:
            lines += ["", f"## Paired against the PCA reference ({pile} pile)", "", *paired_table(rows)]
    for name, piles in (report.get("localisation") or {}).items():
        lines += [
            "",
            f"## Localisation of {name} (reported, never selected on)",
            "",
            "Caught events (any alarm second inside the labelled event, as in the pile table) whose first "
            "alarm second points at one of the event's labelled processes, beside always naming the process "
            "most often attacked among those events (picked on the same pile, so slightly optimistic).",
            "",
            "| Pile | Caught events | Right process | Always naming the most-attacked |",
            "|---|---|---|---|",
        ]
        for pile, x in piles.items():
            lines.append(
                f"| {pile} | {x['caught_events']} | {x['correct']} "
                f"| {x['chance_correct']} ({x['chance_process'] or '-'}) |"
            )
    if loose := report.get("loose_scoring"):
        lines += [
            "",
            "## Looser scoring (reported, never selected on)",
            "",
            f"Line = {loose['quantile']:.1%} quantile of each detector's attack-free validation scores. "
            f"An alarm up to {loose['window_s'] - 1} s after an attack still counts as catching it. "
            "False alarms/day stay strict: alarms overlapping no attack; one long alarm counts once, so read "
            "it with the share of normal time in alarm.",
            "",
            "| Pile | Candidate | Events caught | Alarm already on at start | Median delay s "
            "| False alarms/day | Normal time in alarm |",
            "|---|---|---|---|---|---|---|",
        ]
        for pile, rows in loose["piles"].items():
            for name, x in rows.items():
                delay = "-" if x["median_delay_s"] is None else f"{x['median_delay_s']:.0f}"
                lines.append(
                    f"| {pile} | {name} | {x['caught']}/{x['events']} | {x['already_on']} | {delay} "
                    f"| {x['false_alarms_per_day']:.2f} | {x['normal_time_in_alarm']:.1%} |"
                )
    lines += ["", f"**Champion:** {report['champion']}. {report['champion_reason']}", ""]
    if report.get("sensitivity"):
        lines += [
            "## Knife-edge check: CNN scores with multiplicative noise (validation pile)",
            "",
            "| Candidate | Noise | Anchor change | Caught (min-max) | FA/day (min-max) "
            "| Median TTD s (min-max) |",
            "|---|---|---|---|---|---|",
        ]
        for s in report["sensitivity"]:
            ttd = [t for t in s["median_ttd_s"] if t is not None]
            lines.append(
                f"| {s['candidate']} | {s['noise']:.0%} | {min(s['anchor_change']):+.1%} to "
                f"{max(s['anchor_change']):+.1%} | {min(s['events_caught'])}-{max(s['events_caught'])} "
                f"| {min(s['false_alarms_per_day']):.2f}-{max(s['false_alarms_per_day']):.2f} "
                f"| {f'{min(ttd):.0f}-{max(ttd):.0f}' if ttd else '-'} |"
            )
        lines.append("")
    return "\n".join(lines) + "\n"
