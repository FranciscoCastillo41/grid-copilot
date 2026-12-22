"""A small alert service in memory (built on the alert.v1 golden fixtures) and a scripted model."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from grid_copilot.agent import Agent, Copilot, Role
from grid_copilot.config import Budget, ModelProfile, Prices
from grid_copilot.llm import Completion, LLMError, Usage
from grid_copilot.prompting import load_prompts
from grid_copilot.tools import StaticAlertsReader

REPO = Path(__file__).resolve().parents[2]
FIXTURES = REPO / "contracts" / "fixtures"
INCIDENT = "96fbfd4c261c5b2a5192d9b1"
PRICES = Prices(input=1.0, output=5.0, cache_read=0.1, cache_write=1.25, as_of="2026-12-21", source="test")


def alert_event(kind: str) -> dict[str, Any]:
    return json.loads((FIXTURES / "alert" / f"{kind}.json").read_text())


def incident(plant: str = "plant-01") -> dict[str, Any]:
    opened = alert_event("opened")
    opened["plant"] = plant
    return {
        "id": INCIDENT,
        "plant": plant,
        "status": "open",
        "acknowledged": False,
        "severity": opened["severity"],
        "start_ts_ms": opened["start_ts_ms"],
        "opened_ts_ms": opened["ts_ms"],
        "last_event_ts_ms": opened["ts_ms"],
        "reopens": 0,
        "peak_score": opened["peak_score"],
        "line": opened["line"],
        "model": opened["model"],
        "last_seq": 1,
        "resolved": False,
        "explanations": 0,
        "events": [{"seq": 1, "recorded_at_ms": opened["ts_ms"], "event": opened}],
    }


TAGS = [
    {
        "tag": "P1_FT03",
        "process": "P1 boiler",
        "used_by_model": True,
        "normal_mean": 310.25,
        "normal_std": 12.5,
        "description": "Flow rate of the main water return line",
        "unit": "l/h",
        "range": [0, 2500],
    },
    {
        "tag": "P1_LIT01",
        "process": "P1 boiler",
        "used_by_model": True,
        "normal_mean": 470.5,
        "normal_std": 6.25,
        "description": "Water level of the return water tank",
        "unit": "mm",
        "range": [0, 720],
    },
]


def reader(plant: str = "plant-01", tags: list[dict[str, Any]] | None = None) -> StaticAlertsReader:
    earlier = {
        "id": "0123456789abcdef01234567",
        "plant": plant,
        "status": "resolved",
        "severity": "low",
        "start": "2020-07-06T10:00:00Z",
        "duration_s": 40,
        "peak_over_line": 1.25,
        "top_tags": ["P1_FT03"],
        "acknowledged": True,
        "verdict": "false_alarm",
        "reopens": 0,
        "explanations": 0,
        "opened_ts_ms": 1594029600000,
    }
    plants = [
        {"id": plant, "state": "running", "last_frame_age_s": 0.5, "frames": 3600, "frames_unscored": 0}
        | {"frames_shed": 0}
    ]
    return StaticAlertsReader(
        {INCIDENT: incident(plant)}, [earlier], plants, {plant: tags or copy.deepcopy(TAGS)}
    )


Reply = str | Exception


class ScriptedLLM:
    """Replies from a queue; records every request it received."""

    def __init__(self, name: str, replies: list[Reply], usage: Usage | None = None) -> None:
        self._name = name
        self.replies = list(replies)
        self.requests: list[tuple[str, str, dict[str, Any]]] = []
        self.timeouts: list[float] = []
        self.usage = usage or Usage(input_tokens=1000, output_tokens=200, cache_read_tokens=500)

    @property
    def model(self) -> str:
        return self._name

    def complete(self, system: str, user: str, schema: dict[str, Any], timeout_s: float) -> Completion:
        self.requests.append((system, user, schema))
        self.timeouts.append(timeout_s)
        if not self.replies:
            raise LLMError("script ran out")
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return Completion(text=reply, usage=self.usage)


def profile(name: str) -> ModelProfile:
    return ModelProfile(
        provider="openai_compatible",
        model=name,
        base_url="http://model.test/v1",
        max_output_tokens=1000,
        timeout_s=10,
        prices=PRICES,
    )


TRIAGE = json.dumps(
    {"cause_class": "sensor_fault", "priority": "medium", "reason": "One flow reading is high."}
)
PLAN = json.dumps(
    {
        "calls": [
            {"tool": "get_tag_metadata", "tags": ["P1_FT03", "P1_LIT01"], "process": "none"},
            {"tool": "get_similar_incidents", "tags": ["P1_FT03"], "process": "none"},
            {"tool": "get_eval_stats", "tags": [], "process": "P1"},
        ]
    }
)


def draft(**overrides: Any) -> str:
    d: dict[str, Any] = {
        "summary": "The return-line flow P1_FT03 reads 412.5 l/h, far above its normal 310.25. "
        "The tank level P1_LIT01 is close to normal, so a flow sensor fault is likely.",
        "processes": ["P1 boiler"],
        "tags": ["P1_FT03", "P1_LIT01"],
        "evidence": [
            {"claim": "P1_FT03 read 412.5 against a normal of 310.25 give or take 12.5.", "sources": ["T1"]},
            {"claim": "P1_LIT01 read 455, within its range of 0 to 720 mm.", "sources": ["T1", "T3"]},
            {"claim": "An earlier alarm on P1_FT03 was judged a false alarm.", "sources": ["T4"]},
        ],
        "cause": {
            "class": "sensor_fault",
            "confidence": "medium",
            "reasoning": "The flow jumped while the tank it feeds barely moved, which physics rules out.",
        },
        "priority": "medium",
        "checks": [
            "Compare P1_FT03 with the local flow gauge.",
            "Check the P1_LIT01 trend for a matching rise.",
        ],
        "rule_out": "A high local gauge and a rising level would mean the flow change is real.",
    }
    d.update(overrides)
    return json.dumps(d)


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--update-goldens", action="store_true", help="rewrite contracts/fixtures/explanation")


MakeCopilot = Callable[..., tuple[Copilot, dict[Role, ScriptedLLM]]]


@pytest.fixture
def make_copilot() -> MakeCopilot:
    def make(
        triage: list[Reply] | None = None,
        investigator: list[Reply] | None = None,
        explainer: list[Reply] | None = None,
        alerts: StaticAlertsReader | None = None,
        budget: Budget | None = None,
        clock: Callable[[], float] | None = None,
    ) -> tuple[Copilot, dict[Role, ScriptedLLM]]:
        llms: dict[Role, ScriptedLLM] = {
            "triage": ScriptedLLM("small-model", [TRIAGE] if triage is None else triage),
            "investigator": ScriptedLLM("big-model", [PLAN] if investigator is None else investigator),
            "explainer": ScriptedLLM("big-model", [draft()] if explainer is None else explainer),
        }
        report = json.loads((REPO / "evals" / "results" / "hai-21.03-validation.json").read_text())
        cp = Copilot(
            reader=alerts or reader(),
            agents={role: Agent(llm, profile(llm.model)) for role, llm in llms.items()},
            prompts=load_prompts(),
            budget=budget or Budget(),
            eval_reports={report["run_id"]: report},
        )
        if clock is not None:
            cp.clock = clock
        return cp, llms

    return make
