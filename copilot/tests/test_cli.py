"""The writer, the live stream parser, the shipped configs and the run log."""

from __future__ import annotations

import json
import re
from pathlib import Path

import httpx2
import pytest

from grid_copilot.cli import append_record, sse_events
from grid_copilot.config import load_config
from grid_copilot.publish import ExplanationPublisher, PublishError
from tests.conftest import INCIDENT, MakeCopilot

CONFIGS = Path(__file__).resolve().parents[1] / "configs"


def test_the_publisher_posts_only_to_the_explanations_route() -> None:
    seen: list[tuple[str, str, str]] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        seen.append((req.method, req.url.path, req.headers["authorization"]))
        assert json.loads(req.content) == {"explanation": {"schema": "explanation.v1"}}
        return httpx2.Response(201, json={})

    pub = ExplanationPublisher(
        "http://alerts.test", "annotate-token", 5, transport=httpx2.MockTransport(handler)
    )
    assert pub.publish(INCIDENT, {"schema": "explanation.v1"}) == 201
    assert seen == [("POST", f"/incidents/{INCIDENT}/explanations", "Bearer annotate-token")]


@pytest.mark.parametrize("status", [403, 409, 500])
def test_publisher_errors(status: int) -> None:
    pub = ExplanationPublisher(
        "http://alerts.test", None, 5, transport=httpx2.MockTransport(lambda _: httpx2.Response(status))
    )
    with pytest.raises(PublishError, match=str(status)):
        pub.publish(INCIDENT, {"schema": "explanation.v1"})


def test_sse_events_skip_heartbeats_and_keep_seq() -> None:
    lines = [
        ": heartbeat",
        "",
        "id: 7",
        "event: opened",
        'data: {"kind": "opened", "incident_id": "a"}',
        "",
        "id: 8",
        "event: acknowledged",
        'data: {"kind": "acknowledged", "incident_id": "a"}',
        "",
    ]
    assert list(sse_events(iter(lines))) == [
        (7, {"kind": "opened", "incident_id": "a"}),
        (8, {"kind": "acknowledged", "incident_id": "a"}),
    ]


@pytest.mark.parametrize("name", ["anthropic.yaml", "onprem-vllm.yaml", "deepseek-api.yaml"])
def test_shipped_configs_load_and_point_at_real_files(name: str) -> None:
    cfg = load_config(CONFIGS / name)
    assert all(p.is_file() for p in cfg.eval_reports)
    assert cfg.budget.max_tool_calls == 8
    for role in (cfg.models.triage, cfg.models.investigator, cfg.models.explainer):
        assert role.prices.as_of


def test_run_records_append_as_jsonl(tmp_path: Path, make_copilot: MakeCopilot) -> None:
    cp, _ = make_copilot()
    log = tmp_path / "runs" / "runs.jsonl"
    for _ in range(2):
        append_record(log, cp.explain(INCIDENT))
    lines = [json.loads(line) for line in log.read_text().splitlines()]
    assert len(lines) == 2
    assert lines[0]["trace_id"] == "9940c592339ddab3d1bb73f99752e582"
    assert {c["role"] for c in lines[0]["model_calls"]} == {"triage", "investigator", "explainer"}
    assert lines[0]["model_calls"][0]["usage"]["cache_read_tokens"] == 500


def test_the_publisher_refuses_a_path_that_is_not_an_incident_id() -> None:
    pub = ExplanationPublisher(
        "http://alerts.test", None, 5, transport=httpx2.MockTransport(lambda _: httpx2.Response(201))
    )
    with pytest.raises(PublishError, match="not an incident id"):
        pub.publish("X/ack?x=", {"schema": "explanation.v1"})


def test_watch_needs_a_starting_point_on_its_first_run(tmp_path: Path) -> None:
    from typer.testing import CliRunner

    from grid_copilot.cli import app

    # Rich colours and wraps the usage error by terminal; pin a plain, wide terminal.
    runner = CliRunner(env={"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "200"})
    result = runner.invoke(
        app, ["watch", str(CONFIGS / "anthropic.yaml"), "--state", str(tmp_path / "none.seq")]
    )
    assert result.exit_code == 2
    plain = " ".join(re.sub(r"\x1b\[[0-9;]*m", "", result.output).split())
    assert "first run: pass --after" in plain
