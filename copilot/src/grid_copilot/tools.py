"""The copilot's tools: read-only by construction (ADR 0019).

`AlertsReader` has only GET methods, and `HttpAlertsReader` can only send GET. The registry (`TOOLS`) maps
tool names to functions that read through a reader or from Phase 3 reports on disk; nothing in it can write.
The one writer, `publish.ExplanationPublisher`, is not reachable from here.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import httpx2
from pydantic import JsonValue

from grid_copilot.quarantine import quarantine

PROCESS_BY_PREFIX = {
    "P1": "P1 boiler",
    "P2": "P2 turbine",
    "P3": "P3 water treatment",
    "P4": "P4 HIL power simulation",
}
MAX_TAGS_PER_CALL = 8
MAX_SIMILAR = 5
INCIDENT_ID = re.compile(r"[0-9a-f]{24}")
TAG_NAME = re.compile(r"[A-Za-z0-9_]{1,64}")


def process_of(tag: str) -> str:
    return PROCESS_BY_PREFIX.get(tag.split("_", 1)[0], "unknown")


class ToolError(Exception):
    """A tool call that could not run: bad arguments, budget spent, or the source failed."""


class SourceUnavailableError(ToolError):
    """The alert service could not answer right now; the same request may work later."""


def is_transient(status: int) -> bool:
    """HTTP statuses worth retrying; any other 4xx would fail the same way again."""
    return status >= 500 or status in (408, 429)


class AlertsReader(Protocol):
    """What the copilot may read from the alert service (`alerts_api.v1`). GET only."""

    def incident(self, incident_id: str) -> dict[str, Any]: ...

    def incidents(self, plant: str, opened_until_ms: int, limit: int) -> list[dict[str, Any]]: ...

    def plants(self) -> list[dict[str, Any]]: ...

    def tags(self, plant: str) -> list[dict[str, Any]]: ...


class HttpAlertsReader:
    """`alerts_api.v1` over HTTP with a `read` token. Its only request method is `_get`."""

    def __init__(
        self,
        base_url: str,
        token: str | None,
        timeout_s: float,
        transport: httpx2.BaseTransport | None = None,
    ) -> None:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        self._http = httpx2.Client(base_url=base_url, headers=headers, timeout=timeout_s, transport=transport)

    def _get(self, path: str, params: Mapping[str, str | int] | None = None) -> Any:
        try:
            r = self._http.get(path, params=params)
            r.raise_for_status()
            return r.json()
        except httpx2.HTTPStatusError as e:
            kind = SourceUnavailableError if is_transient(e.response.status_code) else ToolError
            raise kind(f"GET {path}: {e}") from e
        except httpx2.HTTPError as e:
            raise SourceUnavailableError(f"GET {path}: {e}") from e
        except ValueError as e:
            raise ToolError(f"GET {path}: {e}") from e

    def incident(self, incident_id: str) -> dict[str, Any]:
        return self._get(f"/incidents/{incident_id}")

    def incidents(self, plant: str, opened_until_ms: int, limit: int) -> list[dict[str, Any]]:
        params = {"plant": plant, "opened_until_ms": opened_until_ms, "limit": limit, "view": "summary"}
        return self._get("/incidents", params)["incidents"]

    def plants(self) -> list[dict[str, Any]]:
        return self._get("/plants")["plants"]

    def tags(self, plant: str) -> list[dict[str, Any]]:
        return self._get(f"/plants/{plant}/tags")["tags"]


class StaticAlertsReader:
    """An alert service frozen in memory, shaped like `alerts_api.v1` responses (tests, golden set)."""

    def __init__(
        self,
        incidents: Mapping[str, dict[str, Any]],
        summaries: list[dict[str, Any]],
        plants: list[dict[str, Any]],
        tags: Mapping[str, list[dict[str, Any]]],
    ) -> None:
        self._incidents, self._summaries, self._plants, self._tags = incidents, summaries, plants, tags

    def incident(self, incident_id: str) -> dict[str, Any]:
        if incident_id not in self._incidents:
            raise ToolError(f"GET /incidents/{incident_id}: 404")
        return self._incidents[incident_id]

    def incidents(self, plant: str, opened_until_ms: int, limit: int) -> list[dict[str, Any]]:
        rows = [s for s in self._summaries if s["plant"] == plant and s["opened_ts_ms"] < opened_until_ms]
        return [{k: v for k, v in s.items() if k != "opened_ts_ms"} for s in rows][:limit]

    def plants(self) -> list[dict[str, Any]]:
        return self._plants

    def tags(self, plant: str) -> list[dict[str, Any]]:
        if plant not in self._tags:
            raise ToolError(f"GET /plants/{plant}/tags: 404")
        return self._tags[plant]


def load_eval_reports(paths: list[Path]) -> dict[str, dict[str, Any]]:
    """Phase 3 reports by run id (`frozen_run_id` on every alert's model)."""
    reports: dict[str, dict[str, Any]] = {}
    for p in paths:
        report = json.loads(p.read_text())
        reports[report["run_id"]] = report
    return reports


@dataclass
class ToolResult:
    id: str
    tool: str
    args: dict[str, JsonValue]
    ok: bool
    data: Any = None
    error: str | None = None
    # The call failed because the alert service was down, not because it was a bad call.
    unavailable: bool = False
    latency_ms: float = 0.0
    # Text in the result that looked like instructions and was replaced before any model saw it.
    withheld: list[str] = field(default_factory=lambda: [])


@dataclass
class Toolbox:
    """The tools for one incident run: a call budget, ids T1, T2, ... and every result kept for grounding."""

    reader: AlertsReader
    eval_reports: Mapping[str, Mapping[str, Any]]
    max_calls: int
    results: list[ToolResult] = field(default_factory=lambda: [])
    loaded_incident: dict[str, Any] | None = None
    tag_cache: list[dict[str, Any]] | None = None

    def call(self, tool: str, args: dict[str, JsonValue]) -> ToolResult:
        if len(self.results) >= self.max_calls:
            raise ToolError(f"tool budget of {self.max_calls} calls spent")
        fn = TOOLS.get(tool)
        if fn is None:
            raise ToolError(f"unknown tool {tool!r}")
        start = time.monotonic()
        res = ToolResult(id=f"T{len(self.results) + 1}", tool=tool, args=args, ok=True)
        try:
            res.data, res.withheld = quarantine(fn(self, args))
        except ToolError as e:
            res.ok, res.error = False, str(e)
            res.unavailable = isinstance(e, SourceUnavailableError)
        except (KeyError, TypeError, ValueError, IndexError) as e:
            # A malformed response or report is a failed call, never a crash of the run.
            res.ok, res.error = False, f"unexpected data: {type(e).__name__}: {e}"
        res.latency_ms = 1000 * (time.monotonic() - start)
        self.results.append(res)
        return res

    def plant_tags(self, args: Mapping[str, JsonValue]) -> list[str]:
        """The tags a call asks for that the plant has: in its tag dictionary or in the alert. A model may ask
        for any name it likes, so only these are used and published."""
        wanted = _tag_args(args)
        evidence: dict[str, Any] = latest_evidence_event(self.incident())["evidence"]
        rows: list[dict[str, Any]] = [*evidence["top_tags"], *(evidence.get("checks") or [])]
        in_alert: set[str] = {t["tag"] for t in rows}
        if self.tag_cache is None and not in_alert.issuperset(wanted):
            self.tag_cache = self.reader.tags(self.incident()["plant"])
        known = in_alert | {t["tag"] for t in self.tag_cache or []}
        tags = [t for t in wanted if t in known]
        if not tags:
            raise ToolError("the plant has none of these tags")
        return tags

    def incident(self) -> dict[str, Any]:
        if self.loaded_incident is None:
            raise ToolError("get_alert must run first")
        return self.loaded_incident


def _str_list(args: Mapping[str, JsonValue], key: str) -> list[str]:
    v = args.get(key)
    if not isinstance(v, list) or not all(isinstance(t, str) for t in v):
        raise ToolError(f"{key} must be a list of strings")
    return [t for t in v if isinstance(t, str)]


def _tag_args(args: Mapping[str, JsonValue]) -> list[str]:
    """The distinct tag names asked for, at most MAX_TAGS_PER_CALL. Every name is checked, also those past the
    cap: a list that holds anything but tag names is not trusted in part."""
    wanted = list(dict.fromkeys(_str_list(args, "tags")))
    if not wanted or not all(TAG_NAME.fullmatch(t) for t in wanted):
        raise ToolError("tags must be 1 to 8 tag names")
    return wanted[:MAX_TAGS_PER_CALL]


def latest_evidence_event(incident: Mapping[str, Any]) -> dict[str, Any]:
    """The newest engine event that carries evidence (opened, reopened or escalated)."""
    for ev in reversed(incident.get("events") or []):
        e = ev.get("event", {})
        if e.get("kind") in {"opened", "reopened", "escalated"} and (e.get("evidence") or {}).get("top_tags"):
            return e
    raise ToolError("the incident has no event with evidence")


def get_alert(tb: Toolbox, args: Mapping[str, JsonValue]) -> Any:
    """The incident: status, severity, line and the newest evidence (failed checks, readings, bands)."""
    incident_id = args.get("incident_id")
    if not isinstance(incident_id, str) or not INCIDENT_ID.fullmatch(incident_id):
        raise ToolError("incident_id must be 24 hex characters")
    inc = tb.reader.incident(incident_id)
    tb.loaded_incident = inc
    ev = latest_evidence_event(inc)
    model: dict[str, Any] = inc.get("model") or {}
    failed: list[dict[str, Any]] = ev["evidence"].get("checks") or []
    return {
        "incident_id": inc["id"],
        "plant": inc["plant"],
        "status": inc["status"],
        "severity": inc["severity"],
        "start_ts_ms": inc["start_ts_ms"],
        "peak_score": inc["peak_score"],
        "alarm_line": inc["line"],
        "reopens": inc.get("reopens", 0),
        "verdict": inc.get("verdict"),
        "evidence_kind": ev["kind"],
        "evidence_ts_ms": ev["ts_ms"],
        "score_at_evidence": ev.get("score"),
        # The score history is summarised: thousands of per-second scores would cost tokens and, as a pool of
        # numbers, would "ground" almost any small number by coincidence.
        **_score_summary(ev["evidence"].get("scores") or []),
        # Under control checks a tag's `z` is its check's error ratio, not standard deviations: left out, so
        # that nobody reads it as one. The ratio is in `failed_checks`.
        "top_tags": [
            {k: v for k, v in t.items() if k != "z" or not failed} for t in ev["evidence"]["top_tags"]
        ],
        # alert.v1 1.2: what a control check expected and what it read (ADR 0030). A PCA alarm has none.
        # Not named "checks" here: that is what the explanation calls the things an operator can look at.
        **({"failed_checks": failed} if failed else {}),
        "detector_run_id": model.get("frozen_run_id"),
        "dataset_version": model.get("dataset_version"),
    }


def _score_summary(scores: list[float | None]) -> dict[str, Any]:
    known = [s for s in scores if s is not None]
    if not known:
        return {"recent_scores_seconds": len(scores)}
    return {
        "recent_scores_seconds": len(scores),
        "recent_score_min": min(known),
        "recent_score_max": max(known),
        "recent_score_last": known[-1],
    }


def get_plant_status(tb: Toolbox, args: Mapping[str, JsonValue]) -> Any:
    """Whether the plant's data is fresh: state, age of the last frame, frames without a score."""
    plant = tb.incident()["plant"]
    for p in tb.reader.plants():
        if p.get("id") == plant:
            keys = ("id", "state", "last_frame_age_s", "frames", "frames_unscored", "frames_shed")
            return {k: p.get(k) for k in keys}
    raise ToolError(f"plant {plant} is not listed by the alert service")


def get_tag_metadata(tb: Toolbox, args: Mapping[str, JsonValue]) -> Any:
    """What each tag measures: description, unit, range, process and normal band."""
    tags = tb.plant_tags(args)
    if tb.tag_cache is None:
        tb.tag_cache = tb.reader.tags(tb.incident()["plant"])
    by_name = {t["tag"]: t for t in tb.tag_cache}
    keys = ("tag", "description", "unit", "range", "process", "normal_mean", "normal_std")
    # Unknown names are counted, not echoed: a name the model asked for must never become "evidence".
    rows = [{k: by_name[t].get(k) for k in keys} for t in tags if t in by_name]
    return {"tags": rows, "unknown_tags": len(_tag_args(args)) - len(rows)}


def get_similar_incidents(tb: Toolbox, args: Mapping[str, JsonValue]) -> Any:
    """Earlier incidents on this plant that share a top tag, with the operator's verdict. Past only."""
    tags = set(tb.plant_tags(args))
    inc = tb.incident()
    rows = tb.reader.incidents(inc["plant"], opened_until_ms=inc["start_ts_ms"], limit=50)
    keys = ("id", "start", "duration_s", "peak_over_line", "top_tags", "verdict", "status")
    similar = [
        {k: r.get(k) for k in keys}
        for r in rows
        if r.get("id") != inc["id"] and tags & set(r.get("top_tags") or [])
    ]
    return similar[:MAX_SIMILAR]


def get_eval_stats(tb: Toolbox, args: Mapping[str, JsonValue]) -> Any:
    """How this detector did on labelled held-out attacks (Phase 3), overall and for one process."""
    process = args.get("process")
    model: dict[str, Any] = tb.incident().get("model") or {}
    run_id = model.get("frozen_run_id")
    report = tb.eval_reports.get(str(run_id))
    if report is None:
        raise ToolError(f"no Phase 3 report for detector run {run_id}")
    champion = report["champion"]
    pile = report["piles"]["heldout"][champion]
    by_type = pile.get("recall_by_type", {})
    out: dict[str, JsonValue] = {
        "detector_run_id": run_id,
        "detector": champion,
        "dataset_version": report["dataset_version"],
        "heldout_attacks": pile["events"],
        "heldout_attacks_caught": pile["events_caught"],
        "false_alarms_per_day": pile["false_alarms_per_day"]["value"],
        "median_seconds_to_detect": pile["median_ttd_s"]["value"],
    }
    if isinstance(process, str) and process in by_type:
        caught, total = by_type[process]
        out["process"] = process
        out["process_attacks"], out["process_attacks_caught"] = total, caught
    return out


ToolFn = Callable[[Toolbox, Mapping[str, JsonValue]], JsonValue]
TOOLS: dict[str, ToolFn] = {
    "get_alert": get_alert,
    "get_plant_status": get_plant_status,
    "get_tag_metadata": get_tag_metadata,
    "get_similar_incidents": get_similar_incidents,
    "get_eval_stats": get_eval_stats,
}
