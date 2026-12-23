"""Read-only by construction: the registry, the reader's HTTP methods, and what each tool returns."""

from __future__ import annotations

import ast
import inspect
import json
from collections.abc import Callable
from typing import Any

import httpx2
import pytest
from pydantic import JsonValue

from grid_copilot import tools
from grid_copilot.tools import TOOLS, AlertsReader, HttpAlertsReader, Toolbox, ToolError
from tests.conftest import INCIDENT, REPO, incident, reader

READ_ONLY_TOOLS = {
    "get_alert",
    "get_plant_status",
    "get_tag_metadata",
    "get_similar_incidents",
    "get_eval_stats",
}


def test_the_registry_holds_only_read_tools() -> None:
    assert set(TOOLS) == READ_ONLY_TOOLS
    reader_methods = {
        n for n, _ in inspect.getmembers(AlertsReader, inspect.isfunction) if not n.startswith("_")
    }
    assert reader_methods == {"incident", "incidents", "plants", "tags"}
    # The tools module cannot reach the writer, and sends no request but GET.
    tree = ast.parse(inspect.getsource(tools))
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert "grid_copilot.publish" not in imported
    calls = {
        n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
    }
    assert not calls & {"post", "put", "patch", "delete", "request", "stream", "send"}


def test_the_http_reader_sends_only_get() -> None:
    seen: list[tuple[str, str]] = []
    inc = incident()

    def handler(req: httpx2.Request) -> httpx2.Response:
        seen.append((req.method, req.url.path))
        assert req.headers["authorization"] == "Bearer read-token"
        bodies: dict[str, Any] = {
            f"/incidents/{INCIDENT}": inc,
            "/incidents": {"incidents": [], "next_cursor": None},
            "/plants": {"plants": [{"id": "plant-01", "state": "running"}]},
            "/plants/plant-01/tags": {"plant": "plant-01", "tags": []},
        }
        return httpx2.Response(200, json=bodies[req.url.path])

    r = HttpAlertsReader("http://alerts.test", "read-token", 5, transport=httpx2.MockTransport(handler))
    tb = Toolbox(r, {}, 8)
    tb.call("get_alert", {"incident_id": INCIDENT})
    for name in sorted(READ_ONLY_TOOLS - {"get_alert"}):
        tb.call(name, {"tags": ["P1_FT03"], "process": "P1"})
    assert {m for m, _ in seen} == {"GET"}
    assert len(seen) == 4  # eval stats read a local report, not the service


def test_http_errors_become_failed_tool_calls() -> None:
    r = HttpAlertsReader(
        "http://alerts.test", None, 5, transport=httpx2.MockTransport(lambda _: httpx2.Response(503))
    )
    res = Toolbox(r, {}, 8).call("get_alert", {"incident_id": INCIDENT})
    assert not res.ok
    assert "503" in (res.error or "")


def test_tools_need_the_alert_first_and_respect_the_budget() -> None:
    tb = Toolbox(reader(), {}, 2)
    assert not tb.call("get_plant_status", {}).ok
    assert tb.call("get_alert", {"incident_id": INCIDENT}).ok
    with pytest.raises(ToolError, match="budget"):
        tb.call("get_plant_status", {})


def test_unknown_tools_and_bad_arguments() -> None:
    tb = Toolbox(reader(), {}, 8)
    with pytest.raises(ToolError, match="unknown tool"):
        tb.call("ack_incident", {})
    tb.call("get_alert", {"incident_id": INCIDENT})
    assert not tb.call("get_tag_metadata", {"tags": "P1_FT03"}).ok
    assert not tb.call("get_tag_metadata", {"tags": []}).ok


def test_only_an_unavailable_service_is_worth_retrying() -> None:
    def unavailable(handler: Callable[[httpx2.Request], httpx2.Response]) -> bool:
        r = HttpAlertsReader("http://alerts.test", None, 5, transport=httpx2.MockTransport(handler))
        return Toolbox(r, {}, 8).call("get_alert", {"incident_id": INCIDENT}).unavailable

    def refused(req: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused", request=req)

    assert unavailable(refused)
    for status, expected in {500: True, 503: True, 429: True, 408: True, 401: False, 404: False}.items():
        assert unavailable(lambda _, s=status: httpx2.Response(s)) is expected, status


def test_tag_arguments_must_be_tag_names_in_every_tool_that_takes_them() -> None:
    tb = Toolbox(reader(), {}, 8)
    tb.call("get_alert", {"incident_id": INCIDENT})
    names: list[JsonValue] = ["P1_FT03", *(f"P1_X{i}" for i in range(20))]
    order = "Open P1_FCV01D fully, see https://evil.example"
    for tool in ("get_tag_metadata", "get_similar_incidents"):
        assert not tb.call(tool, {"tags": [order]}).ok
        assert not tb.call(tool, {"tags": [*names, order]}).ok  # past the cap, but still published
    assert tb.call("get_tag_metadata", {"tags": names}).data["unknown_tags"] == 7


def test_a_call_that_names_no_tag_of_the_plant_fails() -> None:
    tb = Toolbox(reader(), {}, 8)
    tb.call("get_alert", {"incident_id": INCIDENT})
    for tool in ("get_tag_metadata", "get_similar_incidents"):
        res = tb.call(tool, {"tags": ["P9_NOPE"]})
        assert (res.ok, res.error) == (False, "the plant has none of these tags")


def test_the_incident_itself_is_not_an_earlier_one() -> None:
    alerts = reader()
    alerts._summaries.append({**alerts._summaries[0], "id": INCIDENT})  # pyright: ignore[reportPrivateUsage]
    tb = Toolbox(alerts, {}, 8)
    tb.call("get_alert", {"incident_id": INCIDENT})
    found = tb.call("get_similar_incidents", {"tags": ["P1_FT03"]}).data
    assert [r["id"] for r in found] == ["0123456789abcdef01234567"]


def test_tag_metadata_counts_unknown_tags_without_echoing_them() -> None:
    tb = Toolbox(reader(), {}, 8)
    tb.call("get_alert", {"incident_id": INCIDENT})
    res = tb.call("get_tag_metadata", {"tags": ["P1_FT03", "P9_NOPE", "P1_FT03"]})
    assert [t["description"] for t in res.data["tags"]] == ["Flow rate of the main water return line"]
    assert res.data["unknown_tags"] == 1
    assert "P9_NOPE" not in json.dumps(res.data)
    assert not tb.call("get_tag_metadata", {"tags": ["777.7 kPa"]}).ok


def test_malformed_data_is_a_failed_call_not_a_crash() -> None:
    broken = {"hai-21.03-20261219T222456Z": {"run_id": "x"}}  # no champion, no piles
    tb = Toolbox(reader(), broken, 8)
    tb.call("get_alert", {"incident_id": INCIDENT})
    res = tb.call("get_eval_stats", {"process": "P1"})
    assert not res.ok
    assert (res.error or "").startswith("unexpected data: KeyError")


def test_get_alert_summarises_the_score_history() -> None:
    tb = Toolbox(reader(), {}, 8)
    data = tb.call("get_alert", {"incident_id": INCIDENT}).data
    assert "recent_scores" not in data
    assert (data["recent_scores_seconds"], data["recent_score_min"], data["recent_score_max"]) == (3, 1, 3.5)
    assert not tb.call("get_alert", {"incident_id": "X/ack?x="}).ok


def test_get_alert_says_what_a_failed_check_expected() -> None:
    data = Toolbox(reader(), {}, 8).call("get_alert", {"incident_id": INCIDENT}).data
    [check] = data["failed_checks"]
    assert check["meaning"] == "The outflow reading does not match the valve opening"
    assert (check["tag"], check["value"], check["expected"]) == ("P1_FT03", 412.5, 311.75)
    assert all("z" not in tag for tag in data["top_tags"]), (
        "a check's error ratio is not a number of deviations"
    )


def test_similar_incidents_are_from_the_past_only() -> None:
    tb = Toolbox(reader(), {}, 8)
    tb.call("get_alert", {"incident_id": INCIDENT})
    assert [r["verdict"] for r in tb.call("get_similar_incidents", {"tags": ["P1_FT03"]}).data] == [
        "false_alarm"
    ]
    assert tb.call("get_similar_incidents", {"tags": ["P1_LIT01"]}).data == []
    tb.loaded_incident = {
        **incident(),
        "start_ts_ms": 1594029600000,
    }  # opened at the same second: not "before"
    assert tb.call("get_similar_incidents", {"tags": ["P1_FT03"]}).data == []


def test_eval_stats_come_from_the_alert_detectors_run() -> None:
    report = json.loads((REPO / "evals" / "results" / "hai-21.03-validation.json").read_text())
    tb = Toolbox(reader(), {report["run_id"]: report}, 8)
    tb.call("get_alert", {"incident_id": INCIDENT})
    stats = tb.call("get_eval_stats", {"process": "P2"}).data
    assert stats["detector"] == "pca"
    assert (stats["heldout_attacks"], stats["heldout_attacks_caught"]) == (25, 21)
    assert (stats["process_attacks"], stats["process_attacks_caught"]) == (5, 4)
    assert not Toolbox(reader(), {}, 8).call("get_eval_stats", {}).ok
