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
    cp: Copilot, cfg: CopilotConfig, pub: ExplanationPublisher | None, incident_id: str
) -> RunRecord:
    record = cp.explain(incident_id)
    if pub is not None and record.explanation is not None:
        try:
            # The id from the validated explanation, not the caller's string, names the route written to.
            record.publish_status = pub.publish(record.explanation["incident_id"], record.explanation)
        except PublishError as e:
            record.publish_error = str(e)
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


@app.command()
def watch(config: Path, after: int | None = None, state: Path = Path("artifacts/copilot/watch.seq")) -> None:
    """Follow the live stream; explain each opened, reopened or escalated incident and publish it.

    Resumes after the seq saved in --state. The first run needs --after: the log seq to start after (0 would
    explain, and pay for, every alarm already in the log)."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    if not state.exists() and after is None:
        raise typer.BadParameter("first run: pass --after <seq> (0 replays the whole log)")
    cfg = load_config(config)
    read_token = _token(cfg.alerts.read_token_env)
    cp, pub = build(cfg, read_token), _publisher(cfg)
    last = int(state.read_text()) if state.exists() else (after or 0)
    headers = {"Authorization": f"Bearer {read_token}"} if read_token else {}
    backoff = 1.0
    while True:
        try:
            with httpx2.stream(
                "GET",
                f"{cfg.alerts.base_url}/stream",
                headers={**headers, "Last-Event-ID": str(last)},
                timeout=httpx2.Timeout(cfg.alerts.timeout_s, read=None),
            ) as r:
                r.raise_for_status()
                backoff = 1.0
                for seq, event in sse_events(r.iter_lines()):
                    if event.get("kind") in TRIGGERS:
                        try:
                            _run_one(cp, cfg, pub, str(event.get("incident_id")))
                        except Exception:  # one bad incident must not stop the watcher; it is logged
                            log.exception("incident %s: run failed", event.get("incident_id"))
                    last = seq
                    state.parent.mkdir(parents=True, exist_ok=True)
                    state.write_text(str(last))
        except httpx2.HTTPError as e:
            log.warning("stream: %s; reconnecting in %.0f s", e, backoff)
            time.sleep(backoff)
            backoff = min(backoff * 2, 60.0)
