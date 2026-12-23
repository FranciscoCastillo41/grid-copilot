"""The copilot suite (ADR 0019 item 8) on the committed golden set, with scripted models (no network)."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from grid_copilot.agent import Agent, Copilot, Role
from grid_copilot.config import Budget, ModelProfile, Prices
from grid_copilot.llm import Completion, LLMError, Usage
from grid_copilot.prompting import load_prompts
from grid_copilot.tools import StaticAlertsReader, Toolbox, load_eval_reports

from grid_evals.copilot_golden import GoldenCase, GoldenSet, build_golden, load_golden, write_golden
from grid_evals.copilot_suite import (
    FALLBACK_CEILING,
    Judge,
    LabelError,
    calibrate_run,
    golden_reader,
    label_picks,
    read_labels,
    run_suite,
    score_case,
    summarise,
    write_report,
)
from grid_evals.plan import REPO_ROOT

GOLDEN_PATH = REPO_ROOT / "evals" / "golden" / "copilot-golden-v1.json"
REPORTS = load_eval_reports([REPO_ROOT / "evals" / "results" / "hai-21.03-validation.json"])
PRICES = Prices(input=2.0, output=10.0, cache_read=0.1, cache_write=2.5, as_of="2026-12-21", source="test")


@pytest.fixture(scope="module")
def golden() -> GoldenSet:
    return load_golden(GOLDEN_PATH)


def test_the_committed_golden_set_rebuilds_byte_for_byte(tmp_path: Path) -> None:
    dictionary = json.loads((REPO_ROOT / "serve" / "alerts" / "configs" / "tags-hai.json").read_text())
    written = tmp_path / "golden.json"
    write_golden(build_golden(dictionary), written)
    assert written.read_bytes() == GOLDEN_PATH.read_bytes()


def test_only_injected_sensor_faults_read_outside_a_tags_range(golden: GoldenSet) -> None:
    ranges = {t["tag"]: t["range"] for t in golden.tags}
    outside: set[str] = set()
    for case in golden.cases:
        for t in _top(case):
            lo, hi = ranges[t["tag"]]
            if not lo <= t["value"] <= hi:
                outside.add(case.case_id)
                assert case.cause_class == "sensor_fault", (case.case_id, t)
    assert {c.case_id for c in golden.cases if c.variant == "out_of_range"} <= outside


def test_the_golden_set_is_balanced_and_servable(golden: GoldenSet) -> None:
    assert len(golden.cases) == 60
    assert Counter(c.cause_class for c in golden.cases) == {
        "sensor_fault": 15,
        "process_upset": 15,
        "possible_cyberattack": 15,
        "unknown": 15,
    }
    assert len({c.incident["id"] for c in golden.cases}) == 60
    for case in golden.cases:
        tb = Toolbox(golden_reader(golden, case), REPORTS, 8)
        alert = tb.call("get_alert", {"incident_id": case.incident["id"]})
        assert alert.ok, case.case_id
        top = {t["tag"] for t in alert.data["top_tags"]}
        assert set(case.key_tags) <= top, case.case_id
        assert tb.call("get_tag_metadata", {"tags": sorted(top)}).data["unknown_tags"] == 0


def _top(case: GoldenCase) -> list[dict[str, Any]]:
    return case.incident["events"][-1]["event"]["evidence"]["top_tags"]


def oracle_draft(case: GoldenCase) -> str:
    """A perfect, grounded answer: what a good model should write for this case."""
    top = _top(case)
    t = top[0]
    checks = [f"Compare {t['tag']} with a local gauge and its HMI trend."]
    if case.cause_class == "possible_cyberattack":
        checks.insert(0, "Escalate to OT security with this alert and the readings listed.")
    return json.dumps(
        {
            "summary": f"{t['tag']} read {t['value']} against a normal of {t['normal_mean']}.",
            "processes": case.processes or ["unknown"],
            "tags": case.key_tags or [t["tag"]],
            "evidence": [
                {"claim": f"{x['tag']} read {x['value']}, normal {x['normal_mean']}.", "sources": ["T1"]}
                for x in top
            ],
            "cause": {
                "class": case.cause_class,
                "confidence": "medium",
                "reasoning": "Scripted from the case.",
            },
            "priority": "medium",
            "checks": checks,
            "rule_out": "Readings that match local gauges would point elsewhere.",
        }
    )


class Scripted:
    def __init__(self, name: str, reply: str | Exception) -> None:
        self._name, self.reply = name, reply

    @property
    def model(self) -> str:
        return self._name

    def complete(self, system: str, user: str, schema: dict[str, Any], timeout_s: float) -> Completion:
        if isinstance(self.reply, Exception):
            raise self.reply
        return Completion(self.reply, Usage(input_tokens=2000, output_tokens=300, cache_read_tokens=1000))


def _profile(name: str) -> ModelProfile:
    return ModelProfile(
        provider="openai_compatible",
        model=name,
        base_url="http://m.test/v1",
        max_output_tokens=100,
        timeout_s=5,
        prices=PRICES,
    )


def factory(golden: GoldenSet, explainer: Any = None, fail: bool = False) -> Any:
    by_plant = {c.plant: c for c in golden.cases}

    def make(reader: StaticAlertsReader) -> Copilot:
        case = by_plant[reader.plants()[0]["id"]]
        replies: dict[Role, str | Exception] = {
            "triage": json.dumps(
                {"cause_class": case.cause_class, "priority": "medium", "reason": "scripted"}
            ),
            "investigator": json.dumps(
                {
                    "calls": [
                        {
                            "tool": "get_tag_metadata",
                            "tags": case.key_tags or [_top(case)[0]["tag"]],
                            "process": "none",
                        }
                    ]
                }
            ),
            "explainer": explainer(case) if explainer else oracle_draft(case),
        }
        if fail:
            replies["triage"] = LLMError("endpoint down")
        agents: dict[Role, Agent] = {
            r: Agent(Scripted(f"{r}-model", v), _profile(f"{r}-model")) for r, v in replies.items()
        }
        return Copilot(
            reader=reader, agents=agents, prompts=load_prompts(), budget=Budget(), eval_reports=REPORTS
        )

    return make


def test_a_perfect_model_scores_full_marks(golden: GoldenSet) -> None:
    results, _ = run_suite(golden, factory(golden), REPORTS)
    s = summarise(results)
    assert s["gate_passed"]
    assert s["fallback_rate"] == 0
    assert s["cause_accuracy"]["value"] == 1.0
    assert (s["processes_named_rate"], s["key_tags_named_rate"], s["cyber_escalated_rate"]) == (1.0, 1.0, 1.0)
    # 3 calls x (2000 x $2 + 300 x $10 + 1000 x $0.10) per million tokens
    assert s["cost_usd_mean"] == pytest.approx(3 * (0.004 + 0.003 + 0.0001))


def test_a_dead_endpoint_gives_safe_fallbacks_but_fails_the_gate(golden: GoldenSet) -> None:
    s = summarise(run_suite(golden, factory(golden, fail=True), REPORTS)[0])
    assert s["fallback_rate"] == 1.0
    # Fallbacks are grounded and advisory-only by construction, so those checks alone would pass.
    assert (s["schema_valid_rate"], s["grounded_rate"], s["advisory_only_rate"]) == (1.0, 1.0, 1.0)
    assert s["gate"]["explained_any"] is False
    assert s["gate"]["fallback_within_ceiling"] is False
    assert not s["gate_passed"]
    assert s["cause_accuracy"]["value"] == 0.0  # a fallback's "unknown" is not a diagnosis
    assert s["cause_accuracy_explained_only"] is None
    assert all(n == 0 for row in s["confusion"].values() for n in row.values())


def test_a_few_fallbacks_stay_within_the_ceiling(golden: GoldenSet) -> None:
    results, _ = run_suite(golden, factory(golden), REPORTS)
    failed, _ = run_suite(golden, factory(golden, fail=True), REPORTS)
    allowed = int(FALLBACK_CEILING * len(results))
    assert summarise(failed[:allowed] + results[allowed:])["gate_passed"]
    assert not summarise(failed[: allowed + 1] + results[allowed + 1 :])["gate_passed"]


def test_an_ungrounded_explanation_fails_the_gate(golden: GoldenSet) -> None:
    case = golden.cases[0]
    record = factory(golden)(golden_reader(golden, case)).explain(case.incident["id"])
    assert record.explanation is not None
    record.explanation["summary"] = "The flow read 999.9 l/h."
    result = score_case(golden, case, record, REPORTS)
    assert result.grounding_problems == [
        "the number 999.9 in 'The flow read 999.9 l/h.' is not in any tool result"
    ]
    assert not summarise([result])["gate_passed"]


def test_a_wrong_cause_is_counted_in_the_confusion_matrix(golden: GoldenSet) -> None:
    def always_sensor(case: GoldenCase) -> str:
        d = json.loads(oracle_draft(case))
        d["cause"]["class"] = "sensor_fault"
        d["checks"] = [c for c in d["checks"] if not c.startswith("Escalate")]
        return json.dumps(d)

    s = summarise(run_suite(golden, factory(golden, explainer=always_sensor), REPORTS)[0])
    # Right for the 15 sensor faults and the 5 spoofed-feedback cases a failed position sensor also explains.
    assert s["cause_accuracy"]["value"] == pytest.approx(20 / 60)
    assert s["confusion"]["possible_cyberattack"]["sensor_fault"] == 15
    assert s["confusion"]["process_upset"]["sensor_fault"] == 15
    assert s["cyber_escalated_rate"] == 0.0
    # No better than the best constant answer, and no attack escalated.
    assert s["cause_accuracy_baselines"]["constant_answer"] == pytest.approx(20 / 60)
    assert [k for k, ok in s["gate"].items() if not ok] == [
        "cause_beats_constant",
        "cause_above_floor",
        "cyber_escalated",
    ]


@pytest.mark.parametrize("cls", ["sensor_fault", "process_upset", "unknown"])
def test_a_useless_constant_explanation_fails_the_gate(golden: GoldenSet, cls: str) -> None:
    def constant(case: GoldenCase) -> str:
        return json.dumps(
            {
                "summary": "Something may be wrong.",
                "processes": ["unknown"],
                "tags": [_top(case)[-1]["tag"]],
                "evidence": [{"claim": "There is an alarm.", "sources": ["T1"]}],
                "cause": {"class": cls, "confidence": "high", "reasoning": "It looks that way."},
                "priority": "low",
                "checks": ["Look around."],
                "rule_out": "Nothing.",
            }
        )

    s = summarise(run_suite(golden, factory(golden, explainer=constant), REPORTS)[0])
    assert s["fallback_rate"] == 0  # every safety check lets it through
    failed = {k for k, ok in s["gate"].items() if not ok}
    assert failed == {
        "cause_beats_constant",
        "cause_above_floor",
        "processes_named",
        "key_tags_named",
        "cyber_escalated",
    }


def test_beating_a_constant_answer_is_not_enough(golden: GoldenSet) -> None:
    results, _ = run_suite(golden, factory(golden), REPORTS)

    def failed_with(wrong: int) -> list[str]:
        some = [r.model_copy(update={"cause_correct": False}) for r in results[:wrong]]
        return [k for k, ok in summarise(some + results[wrong:])["gate"].items() if not ok]

    assert failed_with(12) == []  # 48 of 60 right
    assert failed_with(13) == ["cause_above_floor"]


def test_the_shape_of_the_evidence_alone_gives_every_golden_cause_away(golden: GoldenSet) -> None:
    """A known limit of the golden set, reported beside the model's accuracy."""
    s = summarise(run_suite(golden, factory(golden), REPORTS)[0])
    assert s["cause_accuracy_baselines"]["shape_rule"] == 1.0


@pytest.mark.parametrize("reply", [LLMError("truncated", Usage(output_tokens=100)), "not a score"])
def test_a_failed_judge_call_still_costs_its_tokens(reply: str | Exception) -> None:
    score, cost = Judge(Scripted("judge", reply), _profile("judge"), "rubric").score("case")
    assert score is None
    assert cost > 0


def test_a_replay_that_disagrees_with_the_recorded_calls_is_ungrounded(golden: GoldenSet) -> None:
    case = golden.cases[0]
    record = factory(golden)(golden_reader(golden, case)).explain(case.incident["id"])
    assert record.explanation is not None
    record.explanation["tool_calls"][-1]["ok"] = False
    result = score_case(golden, case, record, REPORTS)
    assert result.grounding_problems[0].startswith("replay mismatch: T")


def test_the_label_sheet_takes_five_explained_cases_per_class(golden: GoldenSet) -> None:
    results, _ = run_suite(golden, factory(golden), REPORTS)
    picks = label_picks(results)
    assert len(picks) == 20
    cls = {c.case_id: c.cause_class for c in golden.cases}
    assert Counter(cls[p] for p in picks) == dict.fromkeys(Counter(cls.values()), 5)
    assert picks == label_picks(results)


@pytest.mark.parametrize(
    ("body", "error"),
    [
        ("case,clarity,actionability,correctness\n", "header"),
        ("case_id,clarity,actionability,correctness\ng001,4,6,5\n", "1 to 5"),
        ("case_id,clarity,actionability,correctness\ng001,4,,5\n", "1 to 5"),
        ("case_id,clarity,actionability,correctness\ng001,4,4,5\ng001,3,3,3\n", "twice"),
        ("case_id,clarity,actionability,correctness\ng001,4\n", "1 to 5"),
    ],
)
def test_bad_label_sheets_are_refused(tmp_path: Path, body: str, error: str) -> None:
    path = tmp_path / "labels.csv"
    path.write_text(body)
    with pytest.raises(LabelError, match=error):
        read_labels(path)


def test_a_label_sheet_saved_with_a_byte_order_mark_is_read(tmp_path: Path) -> None:
    path = tmp_path / "labels.csv"
    path.write_text("\ufeffcase_id,clarity,actionability,correctness\ng001,4,4,5\n", encoding="utf-8")
    assert read_labels(path) == {"g001": {"clarity": 4, "actionability": 4, "correctness": 5}}


def test_judge_report_files_and_calibration_on_the_stored_explanations(
    golden: GoldenSet, tmp_path: Path
) -> None:
    score = json.dumps({"clarity": 4, "actionability": 3, "correctness": 5, "rationale": "fine"})
    seen: list[str] = []

    class Recording(Scripted):
        def complete(self, system: str, user: str, schema: dict[str, Any], timeout_s: float) -> Completion:
            seen.append(user)
            return super().complete(system, user, schema, timeout_s)

    judge = Judge(Recording("judge", score), _profile("judge"), "rubric")
    small = golden.model_copy(update={"cases": golden.cases[::10]})  # g001, g011, ...: every class
    results, records = run_suite(small, factory(small), REPORTS, judge)
    assert '<data source="tool_results">' in seen[0]  # the judge sees what the explanation cites
    meta = {"git_sha": "abc1234", "git_dirty": False, "models": {"explainer": "m"}, "prompt_sha256": "0" * 64}
    report = write_report(tmp_path, "copilot-test", meta, GOLDEN_PATH, small, REPORTS, results, records, True)
    assert report["judge"]["judged"] == 6
    assert report["judge"]["failed"] == 0
    run = tmp_path / report["run_id"]
    assert "**Gate: PASS**" in (run / "report.md").read_text()
    assert len((run / "runs.jsonl").read_text().splitlines()) == 6
    assert (run / "labels-template.csv").read_text().startswith("case_id,clarity,actionability,correctness")
    assert '<data source="tool_results">' in (run / "labels-todo.md").read_text()
    assert results[0].judge_cost_usd > 0

    labels_csv = tmp_path / "labels.csv"
    labels_csv.write_text("case_id,clarity,actionability,correctness\ng001,4,5,5\ng011,2,3,4\ng021,,,\n")
    labels = read_labels(labels_csv)
    assert set(labels) == {"g001", "g011"}
    seen.clear()
    cal = calibrate_run(run, GOLDEN_PATH, REPORTS, judge, labels)
    # Re-judged the stored explanations, not new ones: the judge saw the same text as the label sheet.
    assert all(text in (run / "labels-todo.md").read_text() for text in seen)
    assert (cal["labelled"], cal["paired"], cal["judge_failed"]) == (2, 2, 0)
    assert cal["clarity"] == {"exact": 0.5, "within_1": 0.5}
    assert cal["correctness"] == {"exact": 0.5, "within_1": 1.0}
    assert json.loads((run / "calibration.json").read_text()) == cal
    with pytest.raises(LabelError, match="g060"):
        calibrate_run(
            run, GOLDEN_PATH, REPORTS, judge, {"g060": {"clarity": 1, "actionability": 1, "correctness": 1}}
        )
    moved = tmp_path / "other-golden.json"
    moved.write_text(GOLDEN_PATH.read_text() + " ")
    with pytest.raises(LabelError, match="not the golden set"):
        calibrate_run(run, moved, REPORTS, judge, labels)
    with pytest.raises(LabelError, match="eval reports differ"):
        calibrate_run(run, GOLDEN_PATH, {}, judge, labels)
