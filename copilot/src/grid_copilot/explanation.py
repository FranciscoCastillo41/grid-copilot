"""`explanation.v1` (contracts/explanation) and the smaller shapes each model writes.

The models never write ids, trace ids or provenance: they write a `Draft`, and code assembles the
`Explanation` around it (ADR 0019).
"""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator

SCHEMA = "explanation.v1"
TRIAGE_REASON_MAX = 300

Process = Literal["P1 boiler", "P2 turbine", "P3 water treatment", "P4 HIL power simulation", "unknown"]
CauseClass = Literal["sensor_fault", "process_upset", "possible_cyberattack", "unknown"]
Level = Literal["low", "medium", "high"]
ToolName = Literal[
    "get_alert", "get_plant_status", "get_tag_metadata", "get_similar_incidents", "get_eval_stats"
]

_SENTENCE_END = re.compile(r"[.!?](?:\s+|$)")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Evidence(_Strict):
    claim: str = Field(min_length=1, max_length=300)
    sources: list[str] = Field(min_length=1, max_length=8)

    @field_validator("sources")
    @classmethod
    def _source_ids(cls, v: list[str]) -> list[str]:
        if any(not re.fullmatch(r"T[0-9]+", s) for s in v) or len(set(v)) != len(v):
            raise ValueError("sources are distinct tool call ids like T1")
        return v


class Cause(_Strict):
    class_: CauseClass = Field(alias="class")
    confidence: Level
    reasoning: str = Field(min_length=1, max_length=400)


class Draft(_Strict):
    """What the explainer model writes."""

    summary: str = Field(min_length=1, max_length=600)
    processes: list[Process] = Field(min_length=1, max_length=5)
    tags: list[Annotated[str, Field(min_length=1, max_length=64)]] = Field(min_length=1, max_length=8)
    evidence: list[Evidence] = Field(min_length=1, max_length=8)
    cause: Cause
    priority: Level
    checks: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(min_length=1, max_length=5)
    rule_out: str = Field(min_length=1, max_length=400)

    @field_validator("summary")
    @classmethod
    def _three_sentences(cls, v: str) -> str:
        if len(_SENTENCE_END.findall(v.strip())) > 3:
            raise ValueError("summary is at most three sentences")
        return v

    @field_validator("processes", "tags")
    @classmethod
    def _unique(cls, v: list[str]) -> list[str]:
        if len(set(v)) != len(v):
            raise ValueError("items must be unique")
        return v


class Triage(_Strict):
    """What the triage model writes."""

    cause_class: CauseClass
    priority: Level
    reason: str = Field(min_length=1, max_length=TRIAGE_REASON_MAX)

    @field_validator("reason", mode="before")
    @classmethod
    def _clip(cls, v: object) -> object:
        """The reason is a note for the next model, never shown to an operator, so a long one is cut short
        instead of costing the alarm its explanation."""
        return v[:TRIAGE_REASON_MAX] if isinstance(v, str) else v


class PlannedCall(_Strict):
    tool: Literal["get_tag_metadata", "get_similar_incidents", "get_eval_stats"]
    tags: list[str]
    process: Literal["P1", "P2", "P3", "P4", "multi", "none"]


class Plan(_Strict):
    """What the investigator model writes: extra read-only tool calls, run by code after checking."""

    calls: list[PlannedCall] = Field(max_length=6)


class ToolCall(_Strict):
    id: str = Field(pattern=r"^T[0-9]+$")
    tool: ToolName
    args: dict[str, JsonValue]
    ok: bool


class GeneratorModels(_Strict):
    triage: str | None = None
    investigator: str | None = None
    explainer: str | None = None


class Generator(_Strict):
    kind: Literal["llm", "fallback"]
    copilot_version: str = Field(min_length=1)
    prompt_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    models: GeneratorModels
    fallback_reason: str | None = Field(default=None, max_length=300)


class Explanation(Draft):
    schema_: Literal["explanation.v1"] = Field(default=SCHEMA, alias="schema")
    incident_id: str = Field(pattern=r"^[0-9a-f]{24}$")
    trace_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    plant: str = Field(min_length=1)
    tool_calls: list[ToolCall] = Field(min_length=1, max_length=8)
    generator: Generator

    def to_json(self) -> dict[str, Any]:
        """The contract's JSON: aliases, no nulls (optional fields are left out), identity fields first."""
        body = self.model_dump(mode="json", by_alias=True, exclude_none=True)
        head = ("schema", "incident_id", "trace_id", "plant")
        return {k: body[k] for k in head} | {k: v for k, v in body.items() if k not in head}


# Keywords some structured-output engines reject (Anthropic's among them), with the words that tell the model
# the limit instead; the full model is still validated on the client with pydantic after every call.
_UNSUPPORTED = {
    "minLength": "at least {} characters",
    "maxLength": "at most {} characters",
    "minItems": "at least {} items",
    "maxItems": "at most {} items",
    "pattern": "matches {}",
    "uniqueItems": "no repeats",
    "minimum": "at least {}",
    "maximum": "at most {}",
}


def wire_schema(model: type[BaseModel]) -> dict[str, Any]:
    """The JSON Schema sent to the model: every property required, no extra keys, limits in words."""

    def strip(node: Any) -> Any:
        if isinstance(node, dict):
            out: dict[str, Any] = {}
            for k, v in node.items():  # pyright: ignore[reportUnknownVariableType]
                if k in _UNSUPPORTED or k in {"title", "default"}:
                    continue
                out[str(k)] = strip(v)  # pyright: ignore[reportUnknownArgumentType]
            limits = [words.format(node[k]) for k, words in _UNSUPPORTED.items() if k in node]  # pyright: ignore[reportUnknownArgumentType]
            if limits:
                out["description"] = " ".join(
                    filter(None, [out.get("description"), f"Limits: {', '.join(limits)}."])
                )
            if out.get("type") == "object" and "properties" in out:
                out["required"] = sorted(out["properties"])
                out["additionalProperties"] = False
            return out
        if isinstance(node, list):
            return [strip(v) for v in node]  # pyright: ignore[reportUnknownVariableType]
        return node

    return strip(model.model_json_schema(by_alias=True))
