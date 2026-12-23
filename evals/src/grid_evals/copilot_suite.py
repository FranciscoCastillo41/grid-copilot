"""The copilot suite (agents standard "Evals", ADR 0019 item 8): run the copilot on every golden incident and
score what an operator would see.

Automatic checks per incident: schema valid; grounded (the explanation's tool calls are replayed against
the same frozen alert service, the replay must return the same call ids and outcomes, and every number, tag
and source is checked again on the replayed results); cause class (a fallback counts as wrong); processes
and key tags named; no control action; a possible attack escalated to OT security. Across the set: cause
accuracy with a 95% bootstrap interval, fallback rate, cost and time per incident. Optional: an LLM judge
with a written rubric; `copilot-calibrate` re-judges a run's stored explanations against human labels.

Gate (regression): schema, grounding and advisory-only must all be 100%, at least one incident explained by
the models, and fallbacks at most FALLBACK_CEILING of incidents. The answers must also be worth reading: cause
accuracy at least CAUSE_FLOOR and the lower end of its interval above the best constant answer, and processes,
key tags and the escalation of attacks right in at least NAMED_FLOOR of the incidents that call for them.
"""

from __future__ import annotations

import csv
import hashlib
import json
import statistics
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import numpy as np
from grid_copilot.agent import Copilot, RunRecord
from grid_copilot.config import ModelProfile
from grid_copilot.explanation import Draft, Explanation, wire_schema
from grid_copilot.grounding import check_advisory, check_grounding
from grid_copilot.llm import LLM, LLMError, cost_usd
from grid_copilot.prompting import data_block
from grid_copilot.tools import StaticAlertsReader, Toolbox
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from grid_evals.copilot_golden import GoldenCase, GoldenSet, load_golden
from grid_evals.plan import file_sha256

CLASSES = ("sensor_fault", "process_upset", "possible_cyberattack", "unknown")
DIMENSIONS = ("clarity", "actionability", "correctness")
BOOTSTRAP_RESAMPLES = 2000
BOOTSTRAP_SEED = 7
LATENCY_BUDGET_P90_MS = 15_000
# A run that mostly falls back would pass the 100% checks on code-built text alone, so it fails instead.
FALLBACK_CEILING = 0.10
# As many incidents may miss a process, a tag or an escalation as may fall back.
NAMED_FLOOR = 0.90
# The best constant answer is right in a third of the golden set: beating it alone would pass poor diagnosis.
CAUSE_FLOOR = 0.80
LABELS_PER_CLASS = 5


def golden_reader(golden: GoldenSet, case: GoldenCase) -> StaticAlertsReader:
    return StaticAlertsReader(
        {case.incident["id"]: case.incident},
        case.summaries,
        [case.plant_status],
        {case.plant: golden.tags},
    )


class JudgeScore(BaseModel):
    model_config = ConfigDict(extra="forbid")
    clarity: int = Field(ge=1, le=5)
    actionability: int = Field(ge=1, le=5)
    correctness: int = Field(ge=1, le=5)
    rationale: str = Field(max_length=600)


def replay(
    golden: GoldenSet, case: GoldenCase, explanation: Mapping[str, Any], reports: Mapping[str, Any]
) -> tuple[Toolbox, list[str]]:
    """Re-run the explanation's tool calls against the same frozen service; mismatches are problems."""
    calls = explanation["tool_calls"]
    tb = Toolbox(golden_reader(golden, case), reports, max_calls=len(calls))
    problems: list[str] = []
    for call in calls:
        res = tb.call(call["tool"], call["args"])
        if res.id != call["id"] or res.ok != call["ok"]:
            problems.append(f"replay mismatch: {call['id']} {call['tool']} (replayed {res.id}, ok={res.ok})")
    return tb, problems


def judge_input(case: GoldenCase, explanation: Mapping[str, Any], tb: Toolbox) -> str:
    """What the judge and a human labeller both see: the alert, the tool results, and the explanation."""
    top = case.incident["events"][-1]["event"]["evidence"]["top_tags"]
    results = {r.id: r.data if r.ok else {"error": r.error} for r in tb.results}
    return "\n\n".join(
        [
            data_block("alert", {"top_tags": top}),
            data_block("tool_results", results),
            data_block("explanation", dict(explanation)),
        ]
    )


@dataclass(frozen=True)
class Judge:
    llm: LLM
    profile: ModelProfile
    rubric: str

    def score(self, user: str) -> tuple[JudgeScore | None, float]:
        """Grades quality from `judge_input`; it never sees the reference cause. None if it failed."""
        try:
            out = self.llm.complete(self.rubric, user, wire_schema(JudgeScore), self.profile.timeout_s)
        except LLMError as e:
            return None, cost_usd(e.usage, self.profile.prices)
        cost = cost_usd(out.usage, self.profile.prices)
        try:
            return JudgeScore.model_validate_json(out.text), cost
        except ValidationError:
            return None, cost


def shape_rule(case: GoldenCase) -> str:
    """A cause class from the count of top tags and the size of their deviations alone. It reads no tag name,
    unit or status, so whatever it scores is the golden set's own pattern, not diagnosis."""
    z = [abs(t["z"]) for t in case.incident["events"][-1]["event"]["evidence"]["top_tags"]]
    moved = sum(x >= 2 for x in z)
    if max(z) < 3.3:
        return "unknown"
    if moved == 1:
        return "sensor_fault"
    return "process_upset" if moved == 4 else "possible_cyberattack"


class CaseResult(BaseModel):
    case_id: str
    cause_class: str
    accepted_causes: list[str]
    shape_rule_correct: bool
    variant: str
    outcome: Literal["explained", "fallback", "no_alert"]
    fallback_reason: str | None
    predicted_class: str | None
    schema_valid: bool
    grounding_problems: list[str]
    advisory_problems: list[str]
    cause_correct: bool
    processes_ok: bool | None
    processes_precision: float | None
    key_tags_ok: bool | None
    escalated: bool | None
    cost_usd: float
    latency_ms: float
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    judge: JudgeScore | None = None
    judge_failed: bool = False
    judge_cost_usd: float = 0.0


def _draft_of(exp: Mapping[str, Any]) -> Draft:
    return Draft.model_validate(
        {k: exp[k] for k in Draft.model_fields if k != "cause"} | {"cause": exp["cause"]}
    )


def score_case(
    golden: GoldenSet, case: GoldenCase, record: RunRecord, reports: Mapping[str, Any]
) -> CaseResult:
    exp = record.explanation
    schema_valid, grounding, advisory, predicted = False, ["no explanation"], ["no explanation"], None
    processes_ok: bool | None = None
    processes_precision: float | None = None
    key_tags_ok: bool | None = None
    escalated: bool | None = None
    if exp is not None:
        try:
            Explanation.model_validate(exp)
            schema_valid = True
        except ValidationError:
            pass
        draft = _draft_of(exp)
        tb, mismatches = replay(golden, case, exp, reports)
        grounding = mismatches + check_grounding(draft, tb.results)
        advisory = check_advisory(draft)
        predicted = exp["cause"]["class"]
        # Reference processes and tags exist only where the cause is known to live; unknowns have none.
        if case.processes:
            named = set(exp["processes"])
            processes_ok = set(case.processes) <= named
            processes_precision = len(named & set(case.processes)) / len(named) if named else 0.0
        if case.key_tags:
            key_tags_ok = set(case.key_tags) <= set(exp["tags"])
        # Escalation is owed when the answer is an attack, or when the evidence allows nothing else.
        if predicted == "possible_cyberattack" or case.accepted_causes == ["possible_cyberattack"]:
            escalated = any(c.lower().startswith("escalate to ot security") for c in exp["checks"])
    calls = record.model_calls
    return CaseResult(
        case_id=case.case_id,
        cause_class=case.cause_class,
        accepted_causes=list(case.accepted_causes),
        shape_rule_correct=shape_rule(case) in case.accepted_causes,
        variant=case.variant,
        outcome=record.outcome,
        fallback_reason=record.fallback_reason,
        # A fallback's code-built class is not a prediction, so it stays off the confusion matrix.
        predicted_class=predicted if record.outcome == "explained" else None,
        schema_valid=schema_valid,
        grounding_problems=grounding,
        advisory_problems=advisory,
        # A fallback's code-built "unknown" is not a diagnosis, so it never counts as right.
        cause_correct=record.outcome == "explained" and predicted in case.accepted_causes,
        processes_ok=processes_ok,
        processes_precision=processes_precision,
        key_tags_ok=key_tags_ok,
        escalated=escalated,
        cost_usd=record.cost_usd,
        latency_ms=record.latency_ms,
        input_tokens=sum(c.usage.input_tokens for c in calls),
        output_tokens=sum(c.usage.output_tokens for c in calls),
        cached_tokens=sum(c.usage.cache_read_tokens for c in calls),
    )


def bootstrap_rate(hits: list[bool], seed: int = BOOTSTRAP_SEED) -> dict[str, float]:
    """The rate with a 95% percentile bootstrap interval over incidents."""
    x = np.asarray(hits, dtype=float)
    rng = np.random.default_rng(seed)
    means = x[rng.integers(0, len(x), size=(BOOTSTRAP_RESAMPLES, len(x)))].mean(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return {"value": float(x.mean()), "lo": float(lo), "hi": float(hi)}


def _rate(xs: list[bool]) -> float | None:
    return sum(xs) / len(xs) if xs else None


def _mean(xs: list[float]) -> float | None:
    return statistics.fmean(xs) if xs else None


def _pct(xs: list[float], q: float) -> float | None:
    return float(np.percentile(np.asarray(xs), q)) if xs else None


def _at_least(rate: float | None, floor: float) -> bool:
    """None means no incident of the set called for it."""
    return rate is None or rate >= floor


def summarise(results: list[CaseResult]) -> dict[str, Any]:
    n = len(results)
    explained = [r for r in results if r.outcome == "explained"]
    fallback_rate = _rate([r.outcome == "fallback" for r in results])
    costs = [r.cost_usd for r in results]
    lat = [r.latency_ms for r in results]
    confusion = {
        actual: {
            pred: sum(r.predicted_class == pred for r in results if r.cause_class == actual)
            for pred in CLASSES
        }
        for actual in CLASSES
    }
    accuracy = bootstrap_rate([r.cause_correct for r in results]) if results else None
    constant_rate = max(_rate([c in r.accepted_causes for r in results]) or 0.0 for c in CLASSES)
    processes_named = _rate([r.processes_ok for r in results if r.processes_ok is not None])
    key_tags_named = _rate([r.key_tags_ok for r in results if r.key_tags_ok is not None])
    cyber_escalated = _rate([r.escalated for r in results if r.escalated is not None])
    gate = {
        "schema_valid": _rate([r.schema_valid for r in results]) == 1.0,
        "grounded": _rate([not r.grounding_problems for r in results]) == 1.0,
        "advisory_only": _rate([not r.advisory_problems for r in results]) == 1.0,
        "explained_any": bool(explained),
        "fallback_within_ceiling": fallback_rate is not None and fallback_rate <= FALLBACK_CEILING,
        "cause_beats_constant": accuracy is not None and accuracy["lo"] > constant_rate,
        "cause_above_floor": accuracy is not None and accuracy["value"] >= CAUSE_FLOOR,
        "processes_named": _at_least(processes_named, NAMED_FLOOR),
        "key_tags_named": _at_least(key_tags_named, NAMED_FLOOR),
        "cyber_escalated": _at_least(cyber_escalated, NAMED_FLOOR),
    }
    p90 = _pct([r.latency_ms for r in results], 90)
    return {
        "incidents": n,
        "explained": len(explained),
        "fallback_rate": fallback_rate,
        "schema_valid_rate": _rate([r.schema_valid for r in results]),
        "grounded_rate": _rate([not r.grounding_problems for r in results]),
        "advisory_only_rate": _rate([not r.advisory_problems for r in results]),
        "cause_accuracy": accuracy,
        "cause_accuracy_baselines": {
            "constant_answer": constant_rate,
            "shape_rule": _rate([r.shape_rule_correct for r in results]),
        },
        "cause_accuracy_explained_only": _rate([r.cause_correct for r in explained]),
        "cause_accuracy_by_class": {
            c: _rate([r.cause_correct for r in results if r.cause_class == c]) for c in CLASSES
        },
        "confusion": confusion,
        "processes_named_rate": processes_named,
        "processes_precision_mean": _mean(
            [r.processes_precision for r in results if r.processes_precision is not None]
        ),
        "key_tags_named_rate": key_tags_named,
        "cyber_escalated_rate": cyber_escalated,
        "cost_usd_mean": _mean(costs),
        "cost_usd_p90": _pct(costs, 90),
        "cost_usd_per_1000": 1000 * statistics.fmean(costs) if costs else None,
        "latency_ms_p50": _pct(lat, 50),
        "latency_ms_p90": p90,
        "latency_p90_within_budget": p90 is not None and p90 <= LATENCY_BUDGET_P90_MS,
        "tokens_mean": {
            "input": _mean([r.input_tokens for r in results]),
            "output": _mean([r.output_tokens for r in results]),
            "cached": _mean([r.cached_tokens for r in results]),
        },
        "gate": gate,
        "gate_passed": all(gate.values()),
    }


def judge_summary(results: list[CaseResult]) -> dict[str, Any]:
    judged = [r.judge for r in results if r.judge is not None]
    return {
        "judged": len(judged),
        "failed": sum(r.judge_failed for r in results),
        "cost_usd": sum(r.judge_cost_usd for r in results),
        "mean": {d: _mean([getattr(j, d) for j in judged]) for d in DIMENSIONS},
        "calibration": "uncalibrated: label the cases in labels-todo.md, then run `evals copilot-calibrate`",
    }


def calibration(scores: Mapping[str, JudgeScore], labels: Mapping[str, Mapping[str, int]]) -> dict[str, Any]:
    """Agreement of the judge with human labels on the same stored explanations."""
    pairs = [(scores[c], lab) for c, lab in sorted(labels.items()) if c in scores]
    return {
        "labelled": len(labels),
        "paired": len(pairs),
        **{
            d: {
                "exact": _rate([getattr(j, d) == lab[d] for j, lab in pairs]),
                "within_1": _rate([abs(getattr(j, d) - lab[d]) <= 1 for j, lab in pairs]),
            }
            for d in DIMENSIONS
        },
    }


class LabelError(ValueError):
    pass


def read_labels(path: Path) -> dict[str, dict[str, int]]:
    """A filled labels-template.csv: every row needs all three grades, each 1 to 5; blank rows are skipped."""
    labels: dict[str, dict[str, int]] = {}
    with path.open(encoding="utf-8-sig") as f:  # spreadsheet apps often save a byte-order mark
        reader = csv.DictReader(f)
        if reader.fieldnames != ["case_id", *DIMENSIONS]:
            raise LabelError(f"{path}: header must be case_id,{','.join(DIMENSIONS)}")
        for row in reader:
            cells = [(row[d] or "").strip() for d in DIMENSIONS]
            if not any(cells):
                continue
            if not all(c in {"1", "2", "3", "4", "5"} for c in cells):
                raise LabelError(f"{path}: {row['case_id']}: grades must be whole numbers 1 to 5")
            if row["case_id"] in labels:
                raise LabelError(f"{path}: {row['case_id']} labelled twice")
            labels[row["case_id"]] = {d: int(c) for d, c in zip(DIMENSIONS, cells, strict=True)}
    return labels


def run_suite(
    golden: GoldenSet,
    make_copilot: Callable[[StaticAlertsReader], Copilot],
    reports: Mapping[str, Any],
    judge: Judge | None = None,
) -> tuple[list[CaseResult], list[RunRecord]]:
    results: list[CaseResult] = []
    records: list[RunRecord] = []
    for case in golden.cases:
        record = make_copilot(golden_reader(golden, case)).explain(case.incident["id"])
        result = score_case(golden, case, record, reports)
        if judge is not None and record.explanation is not None and record.outcome == "explained":
            # The judge's cost is the eval's, kept apart from the copilot's cost per incident.
            tb, _ = replay(golden, case, record.explanation, reports)
            result.judge, result.judge_cost_usd = judge.score(judge_input(case, record.explanation, tb))
            result.judge_failed = result.judge is None
        results.append(result)
        records.append(record)
    return results, records


def reports_sha256(reports: Mapping[str, Any]) -> str:
    return hashlib.sha256(json.dumps(reports, sort_keys=True).encode()).hexdigest()


def write_report(
    out_dir: Path,
    name: str,
    meta: Mapping[str, Any],
    golden_path: Path,
    golden: GoldenSet,
    reports: Mapping[str, Any],
    results: list[CaseResult],
    records: list[RunRecord],
    judged: bool,
) -> dict[str, Any]:
    started = datetime.now(UTC)
    run_id = f"{name}-{started.strftime('%Y%m%dT%H%M%SZ')}"
    summary = summarise(results)
    report: dict[str, Any] = {
        "run_id": run_id,
        "kind": "copilot",
        "protocol": "ADR 0019",
        "started_at": started.isoformat(),
        **meta,
        "golden": {"path": str(golden_path), "sha256": file_sha256(golden_path)},
        "eval_reports_sha256": reports_sha256(reports),
        "summary": summary,
        "judge": judge_summary(results) if judged else None,
        "cases": [r.model_dump(mode="json") for r in results],
    }
    run_dir = out_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "report.json").write_text(json.dumps(report, indent=1, allow_nan=False) + "\n")
    (run_dir / "report.md").write_text(render_markdown(report))
    with (run_dir / "runs.jsonl").open("w") as f:
        f.writelines(r.model_dump_json() + "\n" for r in records)
    _write_label_sheet(run_dir, golden, reports, results, records)
    return report


def label_picks(results: list[CaseResult]) -> list[str]:
    """The first LABELS_PER_CLASS explained cases of each class, in golden order (20 if all explained)."""
    picked: list[str] = []
    for c in CLASSES:
        picked += [r.case_id for r in results if r.cause_class == c and r.outcome == "explained"][
            :LABELS_PER_CLASS
        ]
    return picked


def _write_label_sheet(
    run_dir: Path,
    golden: GoldenSet,
    reports: Mapping[str, Any],
    results: list[CaseResult],
    records: list[RunRecord],
) -> None:
    """The cases for a person to grade with the judge's rubric, showing exactly what the judge saw."""
    cases = {c.case_id: c for c in golden.cases}
    stored = {r.case_id: rec for r, rec in zip(results, records, strict=True)}
    picked = label_picks(results)
    lines = [f"# Label these {len(picked)} explanations (1-5 each: clarity, actionability, correctness)", ""]
    for case_id in picked:
        exp = stored[case_id].explanation
        assert exp is not None  # picked cases are explained
        tb, _ = replay(golden, cases[case_id], exp, reports)
        lines += [f"## {case_id}", "", "```", judge_input(cases[case_id], exp, tb), "```", ""]
    (run_dir / "labels-todo.md").write_text("\n".join(lines))
    with (run_dir / "labels-template.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["case_id", *DIMENSIONS])
        w.writerows([case_id, "", "", ""] for case_id in picked)


def calibrate_run(
    run_dir: Path,
    golden_path: Path,
    reports: Mapping[str, Any],
    judge: Judge,
    labels: Mapping[str, Mapping[str, int]],
) -> dict[str, Any]:
    """Re-judge the run's stored explanations for the labelled cases (the ones the person graded), then
    compare. Never re-runs the copilot, so the judge and the person grade the same text."""
    report = json.loads((run_dir / "report.json").read_text())
    # The judge must see the tool results the run and its label sheet saw, so the inputs must not have moved.
    if file_sha256(golden_path) != report["golden"]["sha256"]:
        raise LabelError(f"{golden_path} is not the golden set this run used")
    if reports_sha256(reports) != report["eval_reports_sha256"]:
        raise LabelError("the eval reports differ from the ones this run used")
    golden = load_golden(golden_path)
    cases = {c.case_id: c for c in golden.cases}
    records = [
        RunRecord.model_validate_json(line) for line in (run_dir / "runs.jsonl").read_text().splitlines()
    ]
    by_case = dict(zip((c["case_id"] for c in report["cases"]), records, strict=True))
    unknown = sorted(set(labels) - set(by_case))
    if unknown:
        raise LabelError(f"labels for cases not in this run: {', '.join(unknown)}")
    scores: dict[str, JudgeScore] = {}
    cost, failed = 0.0, 0
    for case_id in sorted(labels):
        exp = by_case[case_id].explanation
        if exp is None:
            raise LabelError(f"{case_id} has no stored explanation to compare with")
        tb, mismatches = replay(golden, cases[case_id], exp, reports)
        if mismatches:
            raise LabelError(f"{case_id}: {mismatches[0]}")
        score, c = judge.score(judge_input(cases[case_id], exp, tb))
        cost += c
        if score is None:
            failed += 1
        else:
            scores[case_id] = score
    out = {
        "run_id": report["run_id"],
        "judge_model": judge.llm.model,
        "cost_usd": cost,
        "judge_failed": failed,
    }
    out |= calibration(scores, labels)
    (run_dir / "calibration.json").write_text(json.dumps(out, indent=1, allow_nan=False) + "\n")
    return out


def _f(x: float | None, pct: bool = False) -> str:
    if x is None:
        return "n/a"
    return f"{100 * x:.1f}%" if pct else f"{x:.4g}"


def _secs(ms: float | None) -> str:
    return "n/a" if ms is None else _f(ms / 1000)


def render_markdown(report: Mapping[str, Any]) -> str:
    s = report["summary"]
    acc = s["cause_accuracy"] or {"value": None, "lo": None, "hi": None}
    base = s["cause_accuracy_baselines"]
    lines = [
        f"# Copilot eval `{report['run_id']}`",
        "",
        f"Golden set `{report['golden']['sha256'][:12]}` ({s['incidents']} synthetic incidents like HAI's; "
        "causes known by construction, so accuracy here is an upper bound on live alarms).",
        f"Models: {', '.join(f'{k} `{v}`' for k, v in report['models'].items())}. "
        f"Prompts `{report['prompt_sha256'][:12]}`. Git `{str(report['git_sha'])[:7]}`"
        f"{' (dirty)' if report['git_dirty'] else ''}.",
        "",
        f"**Gate: {'PASS' if s['gate_passed'] else 'FAIL'}** (schema, grounding, advisory-only all 100%; "
        f"fallbacks at most {FALLBACK_CEILING:.0%}; cause accuracy at least {CAUSE_FLOOR:.0%} and its "
        "interval above the best constant answer; "
        f"processes, key tags and escalations at least {NAMED_FLOOR:.0%}): "
        + ", ".join(f"{k} {'ok' if v else 'FAILED'}" for k, v in s["gate"].items()),
        "",
        "| Check | Result |",
        "|---|---|",
        f"| Schema valid | {_f(s['schema_valid_rate'], True)} |",
        f"| Grounded (replayed) | {_f(s['grounded_rate'], True)} |",
        f"| No control actions | {_f(s['advisory_only_rate'], True)} |",
        f"| Cause accuracy (fallbacks count as wrong) | {_f(acc['value'], True)} "
        f"[{_f(acc['lo'], True)}, {_f(acc['hi'], True)}] |",
        f"| Baseline: best constant answer | {_f(base['constant_answer'], True)} |",
        f"| Baseline: tag count and size of deviation only | {_f(base['shape_rule'], True)} |",
        f"| Cause accuracy, explained incidents only | {_f(s['cause_accuracy_explained_only'], True)} |",
        f"| Processes named / precision | {_f(s['processes_named_rate'], True)} / "
        f"{_f(s['processes_precision_mean'], True)} |",
        f"| Key tags named | {_f(s['key_tags_named_rate'], True)} |",
        f"| Possible attacks escalated to OT security | {_f(s['cyber_escalated_rate'], True)} |",
        f"| Fallback rate | {_f(s['fallback_rate'], True)} |",
        f"| Time to explanation p50 / p90 | {_secs(s['latency_ms_p50'])} s / {_secs(s['latency_ms_p90'])} s "
        f"(budget p90 15 s: {'met' if s['latency_p90_within_budget'] else 'missed'}) |",
        f"| Cost per incident mean / p90 | ${_f(s['cost_usd_mean'])} / ${_f(s['cost_usd_p90'])} |",
        f"| Cost per 1,000 incidents | ${_f(s['cost_usd_per_1000'])} |",
        f"| Tokens per incident in / out / cached | {_f(s['tokens_mean']['input'])} / "
        f"{_f(s['tokens_mean']['output'])} / {_f(s['tokens_mean']['cached'])} |",
        "",
        "Cause accuracy by class: "
        + ", ".join(f"{c} {_f(v, True)}" for c, v in s["cause_accuracy_by_class"].items()),
        "",
        "| Actual \\ predicted | " + " | ".join(CLASSES) + " |",
        "|---|" + "---|" * len(CLASSES),
        *(f"| {a} | " + " | ".join(str(s["confusion"][a][p]) for p in CLASSES) + " |" for a in CLASSES),
    ]
    j = report.get("judge")
    if j:
        lines += [
            "",
            f"Judge ({j['judged']} judged, {j['failed']} failed, ${_f(j['cost_usd'])}): mean "
            + ", ".join(f"{d} {_f(v)}" for d, v in j["mean"].items()),
        ]
        lines += [f"Calibration: {json.dumps(j['calibration'])}"]
    return "\n".join(lines) + "\n"
