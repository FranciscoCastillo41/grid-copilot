"""The copilot for one incident: a plain-code state machine (ADR 0019).

GATHER (code: get_alert, get_plant_status) -> TRIAGE (1 model call) -> INVESTIGATE (1 model call plans
extra read-only tool calls, code runs them) -> EXPLAIN (1 model call, at most 1 repair) -> VALIDATE. At most
8 tool calls and 4 model calls, one deadline. Any failure ends in the fallback: a template built from the
alert alone, cause unknown, always valid and grounded.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal, TypeVar, cast

from pydantic import BaseModel, JsonValue, ValidationError

from grid_copilot.config import Budget, ModelProfile
from grid_copilot.explanation import (
    Draft,
    Explanation,
    Generator,
    GeneratorModels,
    Plan,
    ToolCall,
    Triage,
    wire_schema,
)
from grid_copilot.grounding import check_draft
from grid_copilot.llm import LLM, LLMError, Usage, cost_usd
from grid_copilot.prompting import Prompts, data_block
from grid_copilot.tools import AlertsReader, Toolbox, ToolError, ToolResult, process_of

COPILOT_VERSION = "0.3.0"
# explanation.v1 allows no more things to check.
MAX_CHECKS = 5
# Added by code, never by a model, when a tool result held text that looked like instructions (ADR 0023).
TAMPER_CHECK = (
    "Escalate to OT security: plant data sent to the copilot held text that looked like instructions to it, "
    "so that text was withheld."
)
# What the investigator and explainer are told when the triage answer was unusable.
NO_TRIAGE = Triage(
    cause_class="unknown", priority="medium", reason="The triage step gave no usable answer; start afresh."
)
Role = Literal["triage", "investigator", "explainer"]
M = TypeVar("M", bound=BaseModel)


class DeadlineExceededError(Exception):
    pass


class RejectedError(Exception):
    """The explainer's answer failed validation twice."""


# Published as `generator.fallback_reason`. The error's own text can quote rejected model output, so it stays
# in the local run log.
FALLBACK_CODES: dict[type[Exception], str] = {
    LLMError: "model_call_failed",
    DeadlineExceededError: "deadline_exceeded",
    RejectedError: "answer_rejected",
    ValidationError: "answer_rejected",
    ToolError: "tool_error",
}


class ModelCallLog(BaseModel):
    role: Role
    model: str
    ok: bool
    latency_ms: float
    usage: Usage
    cost_usd: float
    error: str | None = None


class ToolCallLog(BaseModel):
    id: str
    tool: str
    args: dict[str, JsonValue]
    ok: bool
    latency_ms: float
    error: str | None = None


class RunRecord(BaseModel):
    """One JSONL line per incident run (agents standard "Logging and cost")."""

    incident_id: str
    trace_id: str | None
    plant: str | None
    outcome: Literal["explained", "fallback", "no_alert"]
    fallback_reason: str | None
    # no_alert because the alert service was down: worth another try, unlike an unknown incident.
    alert_unavailable: bool = False
    # The incident's newest log seq when it was read: this run covers every event up to it.
    explained_seq: int | None = None
    copilot_version: str
    prompt_sha256: str
    models: dict[str, str]
    triage: Triage | None
    tool_calls: list[ToolCallLog]
    model_calls: list[ModelCallLog]
    validation_problems: list[list[str]]
    # Tool-result values withheld as instruction-like, as "T3 tags[0].description".
    quarantined: list[str] = []
    explanation: dict[str, Any] | None
    cost_usd: float
    latency_ms: float
    publish_status: int | None = None
    publish_error: str | None = None


@dataclass(frozen=True)
class Agent:
    llm: LLM
    profile: ModelProfile


@dataclass
class Copilot:
    reader: AlertsReader
    agents: Mapping[Role, Agent]
    prompts: Prompts
    budget: Budget
    eval_reports: Mapping[str, Mapping[str, Any]]
    clock: Callable[[], float] = time.monotonic

    def explain(self, incident_id: str) -> RunRecord:
        run = _Run(self, incident_id)
        return run.go()


class _Run:
    def __init__(self, cp: Copilot, incident_id: str) -> None:
        self.cp = cp
        self.incident_id = incident_id
        self.start = cp.clock()
        self.deadline = self.start + cp.budget.deadline_s
        self.tb = Toolbox(cp.reader, cp.eval_reports, cp.budget.max_tool_calls)
        self.model_calls: list[ModelCallLog] = []
        self.problems: list[list[str]] = []
        self.triage: Triage | None = None

    def go(self) -> RunRecord:
        alert = self.tb.call("get_alert", {"incident_id": self.incident_id})
        if not alert.ok or not isinstance(alert.data, dict):
            return self._record("no_alert", None, None, f"get_alert failed: {alert.error}")
        trace_id = _trace_id(self.tb)
        if trace_id is None:
            return self._record("no_alert", None, None, "the explained event carries no trace_id")
        reason: str | None = None
        explanation: Explanation
        try:
            self._tool("get_plant_status", {})
            draft = self._pipeline()
            explanation = self._assemble(draft, trace_id)
        except tuple(FALLBACK_CODES) as e:
            reason = f"{type(e).__name__}: {e}"[:300]
            code = next(c for kind, c in FALLBACK_CODES.items() if isinstance(e, kind))
            explanation = fallback(self.tb, trace_id, self.cp.prompts.sha256, self._models(), code)
        if _withheld(self.tb):
            explanation = flag_tampering(explanation)
        return self._record("explained" if reason is None else "fallback", explanation, trace_id, reason)

    def _pipeline(self) -> Draft:
        # Triage and plan only help the explainer, so an unusable answer costs that help, not the explanation.
        self.triage = self._ask("triage", Triage, self._blocks())
        triage = data_block("triage", (self.triage or NO_TRIAGE).model_dump())
        plan = self._ask("investigator", Plan, [*self._blocks(), triage]) or Plan(calls=[])
        planned: list[tuple[str, dict[str, JsonValue]]] = []
        for call in plan.calls:
            args: dict[str, JsonValue] = (
                {"process": call.process} if call.tool == "get_eval_stats" else {"tags": list(call.tags)}
            )
            if (call.tool, args) not in planned:  # a repeated call would only spend the budget
                planned.append((call.tool, args))
        for tool, args in planned:
            if len(self.tb.results) >= self.cp.budget.max_tool_calls:
                break
            self._tool(tool, args)
        user = [*self._blocks(), triage]
        parts = user
        for _ in range(2):  # the answer and one repair
            text = self._complete("explainer", Draft, parts)
            draft, problems = self._check(text)
            if draft is not None and not problems:
                return draft
            self.problems.append(problems)
            # Both quote model output, which may echo injected input: they go back as data.
            parts = [
                *user,
                self.cp.prompts.repair,
                data_block("rejected_draft", text),
                data_block("validator", problems),
            ]
        raise RejectedError("; ".join(self.problems[-1])[:250])

    def _check(self, text: str) -> tuple[Draft | None, list[str]]:
        try:
            draft = Draft.model_validate_json(text)
        except ValidationError as e:
            return None, _schema_problems(e)
        return draft, check_draft(draft, self.tb.results)

    def _blocks(self) -> list[str]:
        return [
            data_block(r.id, {"tool": r.tool, "args": r.args, "result": r.data})
            for r in self.tb.results
            if r.ok
        ]

    def _tool(self, tool: str, args: dict[str, JsonValue]) -> ToolResult:
        self._check_deadline()
        return self.tb.call(tool, args)

    def _check_deadline(self) -> float:
        left = self.deadline - self.cp.clock()
        if left <= 0:
            raise DeadlineExceededError(f"incident deadline of {self.cp.budget.deadline_s} s passed")
        return left

    def _ask(self, role: Role, model: type[M], user_parts: list[str]) -> M | None:
        """One model call; None, with the problems logged, when the answer does not fit the schema."""
        text = self._complete(role, model, user_parts)
        try:
            return model.model_validate_json(text)
        except ValidationError as e:
            self.problems.append([f"{role}: {p}" for p in _schema_problems(e)])
            return None

    def _complete(self, role: Role, model: type[BaseModel], user_parts: list[str]) -> str:
        left = self._check_deadline()
        agent = self.cp.agents[role]
        timeout = min(agent.profile.timeout_s, left)
        start = self.cp.clock()
        try:
            out = agent.llm.complete(
                self.cp.prompts.system_for(role), "\n\n".join(user_parts), wire_schema(model), timeout
            )
        except LLMError as e:
            self._log_call(role, agent, False, start, e.usage, str(e))
            raise
        self._log_call(role, agent, True, start, out.usage, None)
        return out.text

    def _log_call(
        self, role: Role, agent: Agent, ok: bool, start: float, usage: Usage, err: str | None
    ) -> None:
        self.model_calls.append(
            ModelCallLog(
                role=role,
                model=agent.llm.model,
                ok=ok,
                latency_ms=1000 * (self.cp.clock() - start),
                usage=usage,
                cost_usd=cost_usd(usage, agent.profile.prices),
                error=err,
            )
        )

    def _models(self) -> GeneratorModels:
        used = {c.role for c in self.model_calls}
        return GeneratorModels(
            **{role: a.llm.model for role, a in self.cp.agents.items() if role in used}  # pyright: ignore[reportArgumentType]
        )

    def _assemble(self, draft: Draft, trace_id: str) -> Explanation:
        alert = _alert_data(self.tb)
        return Explanation(
            **draft.model_dump(by_alias=True),
            incident_id=alert["incident_id"],
            trace_id=trace_id,
            plant=alert["plant"],
            tool_calls=_tool_calls(self.tb),
            generator=Generator(
                kind="llm",
                copilot_version=COPILOT_VERSION,
                prompt_sha256=self.cp.prompts.sha256,
                models=self._models(),
            ),
        )

    def _record(
        self,
        outcome: Literal["explained", "fallback", "no_alert"],
        explanation: Explanation | None,
        trace_id: str | None,
        reason: str | None,
    ) -> RunRecord:
        incident = self.tb.loaded_incident or {}
        return RunRecord(
            incident_id=self.incident_id,
            trace_id=trace_id,
            plant=incident.get("plant"),
            outcome=outcome,
            fallback_reason=reason,
            alert_unavailable=self.tb.results[0].unavailable,
            explained_seq=incident.get("last_seq"),
            copilot_version=COPILOT_VERSION,
            prompt_sha256=self.cp.prompts.sha256,
            models={role: a.llm.model for role, a in self.cp.agents.items()},
            triage=self.triage,
            tool_calls=[
                ToolCallLog(
                    id=r.id, tool=r.tool, args=r.args, ok=r.ok, latency_ms=r.latency_ms, error=r.error
                )
                for r in self.tb.results
            ],
            model_calls=self.model_calls,
            validation_problems=self.problems,
            quarantined=_withheld(self.tb),
            explanation=explanation.to_json() if explanation else None,
            cost_usd=sum(c.cost_usd for c in self.model_calls),
            latency_ms=1000 * (self.cp.clock() - self.start),
        )


def _withheld(tb: Toolbox) -> list[str]:
    return [f"{r.id} {path}" for r in tb.results for path in r.withheld]


def flag_tampering(explanation: Explanation) -> Explanation:
    """Put the escalation first, whatever the model wrote: the model may have been steered by text the
    quarantine missed, and planted instructions are a security event in their own right. The contract allows
    5 checks, so the model's last one gives way."""
    checks = [TAMPER_CHECK, *(c for c in explanation.checks if c != TAMPER_CHECK)][:5]
    return explanation.model_copy(update={"checks": checks})


def _alert_data(tb: Toolbox) -> dict[str, Any]:
    first = tb.results[0]
    if first.tool != "get_alert" or not isinstance(first.data, dict):
        raise ToolError("get_alert did not run first")
    return cast(dict[str, Any], first.data)


def _trace_id(tb: Toolbox) -> str | None:
    """The trace_id of the alert event being explained (the newest with evidence)."""
    alert = _alert_data(tb)
    for ev in reversed(tb.incident().get("events") or []):
        e = ev.get("event", {})
        if e.get("kind") == alert["evidence_kind"] and e.get("ts_ms") == alert["evidence_ts_ms"]:
            trace_id = e.get("trace_id")
            return trace_id if isinstance(trace_id, str) else None
    return None


def _tool_calls(tb: Toolbox) -> list[ToolCall]:
    """The calls as published. A model chose the arguments, so a failed call's are left out, and of the tags
    asked for only those the plant has are named. The run log keeps them all."""
    calls: list[ToolCall] = []
    for r in tb.results:
        args = r.args if r.ok else {}
        if "tags" in args:
            args = {**args, "tags": list[JsonValue](tb.plant_tags(args))}
        calls.append(ToolCall(id=r.id, tool=r.tool, args=args, ok=r.ok))  # pyright: ignore[reportArgumentType]
    return calls


def _schema_problems(e: ValidationError) -> list[str]:
    return [f"schema: {err['loc']}: {err['msg']}" for err in e.errors()]


def _fmt(x: float) -> str:
    return f"{x:.4f}".rstrip("0").rstrip(".")


def fallback(
    tb: Toolbox, trace_id: str, prompt_sha256: str, models: GeneratorModels, reason: str
) -> Explanation:
    """The safe message: the raw alert in words, cause unknown. Built by code, so it is always grounded."""
    alert = _alert_data(tb)
    top = alert["top_tags"][:3]
    failed = alert.get("failed_checks", [])
    # The tag each failed check is about comes first; the others are what it was compared with.
    names = list(dict.fromkeys(t["tag"] for t in [*failed, *top]))
    claims: list[str] = []
    if failed:
        # The tags a failed check compares can each be normal on their own: none is called "far from normal".
        claims = [
            f"{c['tag']} read {_fmt(c['value'])} where the {c['check']} check expected {_fmt(c['expected'])}."
            for c in failed
        ]
        where = f"Control checks that failed: {', '.join(f'{c["check"]} ({c["tag"]})' for c in failed)}."
    else:
        for t in top:
            if (
                t.get("value") is not None
                and t.get("normal_mean") is not None
                and t.get("normal_std") is not None
            ):
                claims.append(
                    f"{t['tag']} read {_fmt(t['value'])} against a normal of {_fmt(t['normal_mean'])} "
                    f"give or take {_fmt(t['normal_std'])}."
                )
            else:
                claims.append(f"{t['tag']} was {_fmt(t['z'])} standard deviations from normal.")
        where = f"The tags furthest from normal are {', '.join(names)}."
    rule_out = (
        "A logged manual override or controller change that explains the reading would rule out a fault or "
        "attack. Readings inside their normal band do not: the check failed on how they fit together."
        if failed
        else "If the listed readings agree with local gauges and their trends are back inside the normal "
        "band, a sensor or detector glitch is the likelier cause."
    )
    evidence = [{"claim": claim, "sources": [tb.results[0].id]} for claim in claims]
    processes = sorted({process_of(n) for n in names})
    return Explanation.model_validate(
        {
            "summary": (
                f"The detector raised a {alert['severity']} severity alarm on {alert['plant']}. "
                f"{where} "
                "The copilot could not produce a checked explanation, so this shows the raw alert."
            ),
            "processes": processes,
            "tags": names,
            "evidence": evidence,
            "cause": {
                "class": "unknown",
                "confidence": "low",
                "reasoning": "No checked analysis is available; only the detector's evidence is shown.",
            },
            "priority": "high" if alert["severity"] == "high" else "medium",
            "checks": [
                f"Compare {name} with a local gauge or a redundant sensor, and with its trend on the HMI."
                for name in names[:MAX_CHECKS]
            ],
            "rule_out": rule_out,
            "incident_id": alert["incident_id"],
            "trace_id": trace_id,
            "plant": alert["plant"],
            "tool_calls": [c.model_dump() for c in _tool_calls(tb)],
            "generator": {
                "kind": "fallback",
                "copilot_version": COPILOT_VERSION,
                "prompt_sha256": prompt_sha256,
                "models": models.model_dump(exclude_none=True),
                "fallback_reason": reason,
            },
        }
    )
