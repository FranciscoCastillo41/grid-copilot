"""`copilot explain <config> <incident>` and `copilot watch <config>`: explain Phase 4 alerts."""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx2
import typer

from grid_copilot.agent import Agent, Copilot, RunRecord
from grid_copilot.config import CopilotConfig, load_config
from grid_copilot.llm import make_llm
from grid_copilot.prompting import load_prompts
from grid_copilot.publish import ExplanationPublisher, PublishError
from grid_copilot.tools import HttpAlertsReader, load_eval_reports

app = typer.Typer(no_args_is_help=True)
log = logging.getLogger("grid_copilot")
TRIGGERS = {"opened", "reopened", "escalated"}
# The service sends a keep-alive every 15 s, so three missed in a row mean the connection is dead.
STREAM_READ_TIMEOUT_S = 45.0


class Backoff:
    """Waits 1, 2, 4, ... seconds between tries, at most 60, and says why."""

    def __init__(self) -> None:
        self._delay_s = 1.0

    def reset(self) -> None:
        self._delay_s = 1.0

    def wait(self, why: str) -> None:
        log.warning("%s; trying again in %.0f s", why, self._delay_s)
        time.sleep(self._delay_s)
        self._delay_s = min(self._delay_s * 2, 60.0)


def build(cfg: CopilotConfig, read_token: str | None) -> Copilot:
    m = cfg.models
    return Copilot(
        reader=HttpAlertsReader(cfg.alerts.base_url, read_token, cfg.alerts.timeout_s),
        agents={
            "triage": Agent(make_llm(m.triage), m.triage),
            "investigator": Agent(make_llm(m.investigator), m.investigator),
            "explainer": Agent(make_llm(m.explainer), m.explainer),
        },
        prompts=load_prompts(),
        budget=cfg.budget,
        eval_reports=load_eval_reports(cfg.eval_reports),
    )


def append_record(path: Path, record: RunRecord) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(record.model_dump_json() + "\n")


def _token(env: str | None) -> str | None:
    return os.environ.get(env) if env else None


def _run_one(
    cp: Copilot, cfg: CopilotConfig, pub: ExplanationPublisher | None, incident_id: str, retry: bool = False
) -> RunRecord:
    """Explain, publish and log one incident. With `retry`, wait out an alert service that is down: reading
    the alert again costs no model call, and a paid explanation is posted again as it is, not made twice."""
    backoff = Backoff()
    record = cp.explain(incident_id)
    while retry and record.alert_unavailable:
        backoff.wait(f"incident {incident_id}: {record.fallback_reason}")
        record = cp.explain(incident_id)
    try:
        if pub is not None and record.explanation is not None:
            _publish(pub, record, record.explanation, retry)
    finally:  # also when stopped while waiting: the log is then the only copy of the explanation
        append_record(cfg.log_path, record)
    log.info(
        "incident %s: %s, %.0f ms, $%.5f, published %s",
        incident_id,
        record.outcome,
        record.latency_ms,
        record.cost_usd,
        record.publish_status or record.publish_error,
    )
    return record


def _publish(pub: ExplanationPublisher, record: RunRecord, explanation: dict[str, Any], retry: bool) -> None:
    backoff = Backoff()
    while True:
        try:
            # The id from the validated explanation, not the caller's string, names the route written to.
            record.publish_status = pub.publish(explanation["incident_id"], explanation)
            record.publish_error = None
            return
        except PublishError as e:
            record.publish_error = str(e)
            if not (retry and e.retryable):
                return
            backoff.wait(f"incident {record.incident_id}: {e}")


@app.command()
def explain(config: Path, incident_id: str, publish: bool = False) -> None:
    """Explain one incident; print the explanation. --publish posts it with the annotate token."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    cfg = load_config(config)
    pub = _publisher(cfg) if publish else None
    record = _run_one(build(cfg, _token(cfg.alerts.read_token_env)), cfg, pub, incident_id)
    typer.echo(json.dumps(record.explanation, indent=2))


def _publisher(cfg: CopilotConfig) -> ExplanationPublisher:
    return ExplanationPublisher(
        cfg.alerts.base_url, _token(cfg.alerts.annotate_token_env), cfg.alerts.timeout_s
    )


def sse_events(lines: Iterator[str]) -> Iterator[tuple[int, dict[str, Any]]]:
    """(seq, alert.v1 event) from a Server-Sent Events line stream; comments and heartbeats are skipped."""
    seq: int | None = None
    data: list[str] = []
    for line in lines:
        if line == "":
            if seq is not None and data:
                yield seq, json.loads("\n".join(data))
            seq, data = None, []
        elif line.startswith("id:"):
            seq = int(line[3:].strip())
        elif line.startswith("data:"):
            data.append(line[5:].strip())


def follow(
    cp: Copilot, cfg: CopilotConfig, pub: ExplanationPublisher, http: httpx2.Client, last: int, state: Path
) -> None:
    """Explain every alarm in the stream after log seq `last`, forever, saving the seq of each event handled.

    An alarm that could not be read or published because the service was down is not passed: the run waits and
    tries again. One that can never work (a 4xx, an unexpected error) is logged and passed, so it cannot block
    the alarms behind it."""
    covered: dict[str, int] = {}  # incident id -> newest seq its last explanation took into account
    backoff = Backoff()
    while True:
        try:
            with http.stream("GET", "/stream", headers={"Last-Event-ID": str(last)}) as r:
                r.raise_for_status()
                for seq, event in sse_events(_resetting(r.iter_lines(), backoff)):
                    incident_id = str(event.get("incident_id"))
                    # In a backlog, the first event's run already read the incident's latest state.
                    if event.get("kind") in TRIGGERS and seq > covered.get(incident_id, 0):
                        try:
                            record = _run_one(cp, cfg, pub, incident_id, retry=True)
                            covered[incident_id] = record.explained_seq or seq
                        except Exception:  # one bad incident must not stop the watcher; it is logged
                            log.exception("incident %s: run failed", incident_id)
                    last = seq
                    covered = {i: s for i, s in covered.items() if s > last}
                    state.parent.mkdir(parents=True, exist_ok=True)
                    state.write_text(str(last))
            why = "the service closed the stream"
        except httpx2.HTTPError as e:
            why = f"{type(e).__name__}: {e}"
        backoff.wait(f"stream: {why}")


def _resetting(lines: Iterator[str], backoff: Backoff) -> Iterator[str]:
    """The same lines; a stream that delivers anything, even a keep-alive, is healthy again."""
    for line in lines:
        backoff.reset()
        yield line


@app.command()
def watch(config: Path, after: int | None = None, state: Path = Path("artifacts/copilot/watch.seq")) -> None:
    """Follow the live stream; explain each opened, reopened or escalated incident and publish it.

    Resumes after the seq saved in --state. The first run needs --after: the log seq to start after (0 would
    explain, and pay for, every alarm already in the log)."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    if state.exists():
        last = int(state.read_text())
        if after is not None:
            log.warning("--after %d ignored: resuming after seq %d from %s", after, last, state)
    elif after is not None:
        last = after
    else:
        raise typer.BadParameter("first run: pass --after <seq> (0 replays the whole log)")
    cfg = load_config(config)
    read_token = _token(cfg.alerts.read_token_env)
    http = httpx2.Client(
        base_url=cfg.alerts.base_url,
        headers={"Authorization": f"Bearer {read_token}"} if read_token else {},
        timeout=httpx2.Timeout(cfg.alerts.timeout_s, read=STREAM_READ_TIMEOUT_S),
    )
    follow(build(cfg, read_token), cfg, _publisher(cfg), http, last, state)
