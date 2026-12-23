"""`copilot explain <config> <incident>` and `copilot watch <config>`: explain Phase 4 alerts."""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import httpx2
import typer

from grid_copilot.agent import Agent, Copilot, RunRecord
from grid_copilot.config import CopilotConfig, load_config
from grid_copilot.llm import make_llm
from grid_copilot.prompting import load_prompts
from grid_copilot.publish import ExplanationPublisher, PublishError
from grid_copilot.tools import AlertsReader, HttpAlertsReader, SourceUnavailableError, load_eval_reports

app = typer.Typer(no_args_is_help=True)
log = logging.getLogger("grid_copilot")
TRIGGERS = {"opened", "reopened", "escalated"}
# The service sends a keep-alive every 15 s, so three missed in a row mean the connection is dead.
STREAM_READ_TIMEOUT_S = 45.0
# An incident that keeps failing while the service works gets this many tries (15 s of waiting in all), then
# steps aside for the alarms behind it and gets one more try after each of these waits.
TRIES = 5
RETRY_AFTER_S = (60, 300, 1500)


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


def _attempt(
    cp: Copilot, pub: ExplanationPublisher | None, incident_id: str, record: RunRecord | None = None
) -> tuple[RunRecord, str | None]:
    """One try at explaining and publishing an incident: the run, and why it is worth another try (None: it
    is done, or can never work). Pass the run back to post the explanation it paid for, not make a second."""
    if record is None or record.explanation is None:
        record = cp.explain(incident_id)
        if record.alert_unavailable:
            return record, record.fallback_reason
    if pub is not None and record.explanation is not None:
        try:
            # The id from the validated explanation, not the caller's string, names the route written to.
            record.publish_status = pub.publish(record.explanation["incident_id"], record.explanation)
            record.publish_error = None
        except PublishError as e:
            record.publish_error = str(e)
            if e.retryable:
                return record, str(e)
    return record, None


def _finish(cfg: CopilotConfig, record: RunRecord) -> None:
    append_record(cfg.log_path, record)
    log.info(
        "incident %s: %s, %.0f ms, $%.5f, published %s",
        record.incident_id,
        record.outcome,
        record.latency_ms,
        record.cost_usd,
        record.publish_status or record.publish_error,
    )


@app.command()
def explain(config: Path, incident_id: str, publish: bool = False) -> None:
    """Explain one incident; print the explanation. --publish posts it with the annotate token."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    cfg = load_config(config)
    pub = _publisher(cfg) if publish else None
    record, _ = _attempt(build(cfg, _token(cfg.alerts.read_token_env)), pub, incident_id)
    _finish(cfg, record)
    typer.echo(json.dumps(record.explanation, indent=2))


def _publisher(cfg: CopilotConfig) -> ExplanationPublisher:
    return ExplanationPublisher(
        cfg.alerts.base_url, _token(cfg.alerts.annotate_token_env), cfg.alerts.timeout_s
    )


def sse_events(lines: Iterator[str]) -> Iterator[tuple[int, dict[str, Any]]]:
    """(seq, alert.v1 event) from a Server-Sent Events line stream; comments and heartbeats are skipped, and
    so, with a warning, is an event that cannot be read."""
    seq = ""
    data: list[str] = []
    for line in lines:
        if line == "":
            if seq and data:
                try:
                    event = json.loads("\n".join(data))
                    if not isinstance(event, dict):
                        raise ValueError("the event is not a JSON object")
                    parsed = int(seq), cast(dict[str, Any], event)
                except ValueError as e:
                    log.warning("stream: skipped a malformed event (id %.40r): %s", seq, e)
                else:
                    yield parsed
            seq, data = "", []
        elif line.startswith("id:"):
            seq = line[3:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].strip())


def save_seq(state: Path, seq: int) -> None:
    """Replace the file whole, so that a crash leaves the old seq or the new one, never half of one."""
    state.parent.mkdir(parents=True, exist_ok=True)
    tmp = state.with_name(state.name + ".tmp")
    tmp.write_text(str(seq))
    os.replace(tmp, state)


def read_seq(state: Path) -> int:
    text = state.read_text().strip()
    if not text.isdecimal():
        raise typer.BadParameter(
            f"{state} holds no log seq ({text[:40]!r}): delete it and pass --after <seq>, where to start"
        )
    return int(text)


def _service_down(reader: AlertsReader) -> bool:
    """Whether the whole service is out, not only the request that failed."""
    try:
        reader.plants()
    except SourceUnavailableError:
        return True
    except Exception as e:  # it answered, if badly: it is up
        log.warning("GET /plants: %s", e)
    return False


@dataclass
class Alarm:
    seq: int  # the oldest log seq a restart must see again while this is not settled
    incident_id: str
    record: RunRecord | None = None
    retries: int = 0
    due: float = 0.0


class Watcher:
    """Explains every alarm in the stream after log seq `last`, one at a time.

    While the service is down it waits on the alarm at hand. An incident that fails while the service works is
    set aside after TRIES and tried again at RETRY_AFTER_S; then it is given up, with an error in the log. One
    that can never work (a 4xx, an unexpected error) is logged and passed at once.

    The saved seq is always below every alarm not yet settled (published, passed or given up), so a restart
    loses none. The price: alarms already explained behind one that was set aside are explained again."""

    def __init__(
        self, cp: Copilot, cfg: CopilotConfig, pub: ExplanationPublisher, last: int, state: Path
    ) -> None:
        self._cp, self._cfg, self._pub, self._last, self._state = cp, cfg, pub, last, state
        self._covered: dict[str, int] = {}  # incident id -> newest seq its last explanation took into account
        self._unsettled: dict[str, Alarm] = {}  # by incident id: the one at hand and those set aside

    def follow(self, http: httpx2.Client) -> None:
        """Forever."""
        backoff = Backoff()
        try:
            while True:
                try:
                    with http.stream("GET", "/stream", headers={"Last-Event-ID": str(self._last)}) as r:
                        r.raise_for_status()
                        for seq, event in sse_events(self._between(r.iter_lines(), backoff)):
                            self._handle(seq, event)
                    why = "the service closed the stream"
                except httpx2.HTTPError as e:
                    why = f"{type(e).__name__}: {e}"
                backoff.wait(f"stream: {why}")
        finally:  # stopped: the run log is then the only copy of an explanation not yet posted
            for alarm in self._unsettled.values():
                self._log_unposted(alarm)

    def _between(self, lines: Iterator[str], backoff: Backoff) -> Iterator[str]:
        """The same lines. A stream that delivers anything, even a keep-alive, is healthy again, and its
        keep-alives give the alarms set aside their turn on a quiet day."""
        for line in lines:
            backoff.reset()
            for alarm in [a for a in self._unsettled.values() if time.monotonic() >= a.due]:
                self._work(alarm, tries=1)
                self._save()
            yield line

    def _handle(self, seq: int, event: dict[str, Any]) -> None:
        incident_id = str(event.get("incident_id"))
        # In a backlog, the first event's run already read the incident's latest state.
        if event.get("kind") in TRIGGERS and seq > self._covered.get(incident_id, 0):
            alarm = Alarm(seq, incident_id)
            if earlier := self._unsettled.get(incident_id):  # the new run explains both
                self._log_unposted(earlier)
                alarm.seq = earlier.seq
            self._work(alarm, TRIES)
        self._last = seq
        self._covered = {i: s for i, s in self._covered.items() if s > seq}
        self._save()

    def _work(self, alarm: Alarm, tries: int) -> None:
        self._unsettled[alarm.incident_id] = alarm
        try:
            record, why = self._try(alarm, tries)
            if why is not None and alarm.retries < len(RETRY_AFTER_S):
                delay_s = RETRY_AFTER_S[alarm.retries]
                alarm.retries += 1
                alarm.due = time.monotonic() + delay_s
                log.warning("incident %s: set aside for %d s: %s", alarm.incident_id, delay_s, why)
                return
            if why is not None:
                log.error("incident %s: given up, nothing published: %s", alarm.incident_id, why)
            _finish(self._cfg, record)
        except Exception:  # one bad incident must not stop the watcher; it is logged
            log.exception("incident %s: run failed", alarm.incident_id)
        del self._unsettled[alarm.incident_id]

    def _try(self, alarm: Alarm, tries: int) -> tuple[RunRecord, str | None]:
        """Up to `tries` attempts, not counting those made while the service is down."""
        backoff = Backoff()
        while True:
            alarm.record, why = _attempt(self._cp, self._pub, alarm.incident_id, alarm.record)
            if alarm.record.explained_seq is not None:
                self._covered[alarm.incident_id] = alarm.record.explained_seq
            if why is None:
                return alarm.record, None
            if not _service_down(self._cp.reader):
                tries -= 1
                if tries == 0:
                    return alarm.record, why
            backoff.wait(f"incident {alarm.incident_id}: {why}")

    def _log_unposted(self, alarm: Alarm) -> None:
        if alarm.record is not None and alarm.record.explanation is not None:
            append_record(self._cfg.log_path, alarm.record)

    def _save(self) -> None:
        save_seq(self._state, min([self._last, *(a.seq - 1 for a in self._unsettled.values())]))


@app.command()
def watch(config: Path, after: int | None = None, state: Path = Path("artifacts/copilot/watch.seq")) -> None:
    """Follow the live stream; explain each opened, reopened or escalated incident and publish it.

    Resumes after the seq saved in --state. The first run needs --after: the log seq to start after (0 would
    explain, and pay for, every alarm already in the log)."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    if state.exists():
        last = read_seq(state)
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
    Watcher(build(cfg, read_token), cfg, _publisher(cfg), last, state).follow(http)
