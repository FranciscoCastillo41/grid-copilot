"""The writer, the live stream parser, the shipped configs and the run log."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx2
import pytest
from typer.testing import CliRunner

from grid_copilot import cli
from grid_copilot.cli import append_record, sse_events
from grid_copilot.config import load_config
from grid_copilot.publish import ExplanationPublisher, PublishError
from grid_copilot.tools import HttpAlertsReader
from tests.conftest import INCIDENT, TAGS, MakeCopilot, incident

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


@pytest.mark.parametrize(
    ("status", "retryable"), [(403, False), (409, False), (429, True), (500, True), (503, True)]
)
def test_publisher_errors(status: int, retryable: bool) -> None:
    pub = ExplanationPublisher(
        "http://alerts.test", None, 5, transport=httpx2.MockTransport(lambda _: httpx2.Response(status))
    )
    with pytest.raises(PublishError, match=str(status)) as e:
        pub.publish(INCIDENT, {"schema": "explanation.v1"})
    assert e.value.retryable is retryable


def test_an_explanation_that_already_stands_counts_as_published() -> None:
    pub = ExplanationPublisher(
        "http://alerts.test", None, 5, transport=httpx2.MockTransport(lambda _: httpx2.Response(200))
    )
    assert pub.publish(INCIDENT, {"schema": "explanation.v1"}) == 200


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
    for bad in ("X/ack?x=", f"{INCIDENT}/ack"):
        with pytest.raises(PublishError, match="not an incident id"):
            pub.publish(bad, {"schema": "explanation.v1"})


def test_watch_needs_a_starting_point_on_its_first_run(tmp_path: Path) -> None:
    # Rich colours and wraps the usage error by terminal; pin a plain, wide terminal.
    runner = CliRunner(env={"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "200"})
    result = runner.invoke(
        cli.app, ["watch", str(CONFIGS / "anthropic.yaml"), "--state", str(tmp_path / "none.seq")]
    )
    assert result.exit_code == 2
    plain = " ".join(re.sub(r"\x1b\[[0-9;]*m", "", result.output).split())
    assert "first run: pass --after" in plain


class StopWatching(BaseException):
    """Ends the endless loop from inside a test; not an Exception, so the loop cannot swallow it."""


OTHER = "f" * 24  # an incident the service does not know
STREAM, INCIDENT_PATH, POST = "/stream", f"/incidents/{INCIDENT}", f"/incidents/{INCIDENT}/explanations"


@dataclass
class Service:
    """An alert service whose stream sends its `log` (seq, kind, incident) and closes. `down` lists what the
    next requests to a path get before it works again: an HTTP status, or 0 for a refused connection."""

    log: list[tuple[int, str, str]] = field(default_factory=list[tuple[int, str, str]])
    down: dict[str, list[int]] = field(default_factory=dict[str, list[int]])
    incident_seq: int | None = None  # the newest event the incident holds when read; None: the log's last
    requests: list[httpx2.Request] = field(default_factory=list[httpx2.Request])

    def __call__(self, req: httpx2.Request) -> httpx2.Response:
        self.requests.append(req)
        path = req.url.path
        if self.down.get(path):
            status = self.down[path].pop(0)
            if status == 0:
                raise httpx2.ConnectError("connection refused", request=req)
            return httpx2.Response(status)
        if path == STREAM:
            after = int(req.headers["last-event-id"])
            events = [(s, {"kind": k, "incident_id": i}) for s, k, i in self.log if s > after]
            return httpx2.Response(
                200, text="".join(f"id: {s}\ndata: {json.dumps(e)}\n\n" for s, e in events)
            )
        if path == POST:
            return httpx2.Response(201, json={})
        bodies: dict[str, object] = {
            INCIDENT_PATH: incident()
            | {"last_seq": self.incident_seq or max((s for s, _, _ in self.log), default=0)},
            "/plants": {"plants": [{"id": "plant-01", "state": "running"}]},
            "/plants/plant-01/tags": {"tags": TAGS},
            "/incidents": {
                "incidents": [{"id": "0" * 24, "top_tags": ["P1_FT03"], "verdict": "false_alarm"}]
            },
        }
        return httpx2.Response(200, json=bodies[path]) if path in bodies else httpx2.Response(404)

    def to(self, path: str) -> list[httpx2.Request]:
        return [r for r in self.requests if r.url.path == path]


@dataclass
class Watched:
    waits: list[float]
    model_calls: int
    saved: str | None
    runs: list[dict[str, Any]]


Watch = Callable[..., Watched]


@pytest.fixture
def watch(make_copilot: MakeCopilot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Watch:
    def run(service: Service, waits_allowed: int = 1, args: tuple[str, ...] = ("--after", "0")) -> Watched:
        """`copilot watch` against the service, stopped at its nth wait. The scripted models hold one
        explanation, so a second paid run would show as a fallback."""
        waits: list[float] = []

        def sleep(seconds: float) -> None:
            waits.append(seconds)
            if len(waits) == waits_allowed:
                raise StopWatching

        real_client = httpx2.Client

        def client(**kw: Any) -> httpx2.Client:
            kw["transport"] = httpx2.MockTransport(service)
            return real_client(**kw)

        monkeypatch.setattr(cli.time, "sleep", sleep)
        monkeypatch.setattr(httpx2, "Client", client)
        cp, llms = make_copilot()
        cp.reader = HttpAlertsReader("http://alerts.test", None, 5)
        monkeypatch.setattr(cli, "build", lambda *_: cp)  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
        config = tmp_path / "copilot.yaml"
        config.write_text((CONFIGS / "onprem-vllm.yaml").read_text().replace("../../artifacts/copilot/", ""))
        state = tmp_path / "watch.seq"
        with pytest.raises(StopWatching):
            CliRunner().invoke(
                cli.app, ["watch", str(config), "--state", str(state), *args], catch_exceptions=False
            )
        log = tmp_path / "runs.jsonl"
        return Watched(
            waits=waits,
            model_calls=sum(len(llm.requests) for llm in llms.values()),
            saved=state.read_text() if state.exists() else None,
            runs=[json.loads(line) for line in log.read_text().splitlines()] if log.exists() else [],
        )

    return run


def test_watch_explains_publishes_and_saves_its_place(watch: Watch) -> None:
    service = Service(log=[(1, "opened", INCIDENT), (2, "acknowledged", INCIDENT)])
    out = watch(service)
    assert [(r["outcome"], r["publish_status"]) for r in out.runs] == [("explained", 201)]
    assert out.saved == "2"
    # Three missed keep-alives (the service sends one every 15 s) end a dead connection.
    assert service.to(STREAM)[0].extensions["timeout"]["read"] == 45


@pytest.mark.parametrize("failure", [0, 503])
def test_an_alarm_waits_for_a_service_that_is_down(watch: Watch, failure: int) -> None:
    service = Service(log=[(1, "opened", INCIDENT)], down={INCIDENT_PATH: [failure] * 3})
    stopped = watch(service, waits_allowed=2)
    assert (stopped.saved, stopped.model_calls) == (None, 0)  # not passed, and nothing paid
    out = watch(service, waits_allowed=2)
    assert (out.saved, [r["outcome"] for r in out.runs]) == ("1", ["explained"])


def test_a_failed_post_is_sent_again_without_paying_for_a_second_explanation(watch: Watch) -> None:
    service = Service(log=[(1, "opened", INCIDENT)], down={POST: [503, 0, 500]})
    out = watch(service, waits_allowed=4)
    posts = [r.content for r in service.to(POST)]
    assert len(posts) == 4
    assert len(set(posts)) == 1
    assert out.model_calls == 3
    assert out.waits == [1, 2, 4, 1]  # the last is the closed stream
    assert [(r["publish_status"], r["publish_error"]) for r in out.runs] == [(201, None)]
    assert out.saved == "1"


def test_an_explanation_still_unpublished_when_stopped_is_in_the_run_log(watch: Watch) -> None:
    out = watch(Service(log=[(1, "opened", INCIDENT)], down={POST: [503]}))
    assert out.saved is None
    assert out.runs[0]["explanation"]["incident_id"] == INCIDENT
    assert "503" in out.runs[0]["publish_error"]


def test_failures_that_cannot_pass_do_not_block_the_next_alarm(watch: Watch) -> None:
    service = Service(log=[(1, "opened", OTHER), (2, "opened", INCIDENT)], down={POST: [409]})
    out = watch(service)
    assert [r["outcome"] for r in out.runs] == ["no_alert", "explained"]
    assert "409" in out.runs[1]["publish_error"]
    assert (out.waits, out.saved) == ([1], "2")


def test_a_backlog_of_one_incident_is_explained_once(watch: Watch) -> None:
    kinds = ["opened", "escalated", "reopened"]
    service = Service(log=[(i, k, INCIDENT) for i, k in enumerate(kinds, 1)])
    out = watch(service)
    assert (len(out.runs), len(service.to(POST)), out.saved) == (1, 1, "3")


def test_an_event_newer_than_the_state_explained_gets_its_own_run(watch: Watch) -> None:
    log = [(1, "opened", INCIDENT), (2, "escalated", INCIDENT)]
    assert len(watch(Service(log, incident_seq=1)).runs) == 2


def test_reconnecting_backs_off_also_when_the_stream_closes_cleanly(watch: Watch) -> None:
    assert watch(Service(), waits_allowed=8).waits == [1, 2, 4, 8, 16, 32, 60, 60]
    assert watch(Service(down={STREAM: [0, 503]}), waits_allowed=3).waits == [1, 2, 4]


def test_watch_resumes_from_the_saved_seq_and_says_when_after_is_ignored(
    watch: Watch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    (tmp_path / "watch.seq").write_text("7")
    service = Service()
    watch(service)
    assert service.to(STREAM)[0].headers["last-event-id"] == "7"
    assert "--after 0 ignored: resuming after seq 7" in caplog.text
