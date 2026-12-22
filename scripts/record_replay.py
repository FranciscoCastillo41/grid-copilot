"""Record the public dashboard replay (ADR 0023): HAI 21.03 test files through the real alert service.

    just record-replay

Writes dashboard/replay/recording.json: every alarm the service raised, exactly as its API returned it, the
labelled attacks, and one explanation per alarm of the last test file. No model runs: the explanations are
prepared texts (dashboard/replay/drafts.json) that go through the copilot's own tools and grounding check, and
their `generator` says so. Needs `just fetch-hai`, `just ingest` and `just checks-parity` first.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx2
import polars as pl
from grid_copilot.agent import Agent, Copilot
from grid_copilot.config import Budget, ModelProfile, Prices
from grid_copilot.explanation import Plan, PlannedCall, Triage
from grid_copilot.llm import Completion, Usage
from grid_copilot.prompting import load_prompts
from grid_copilot.tools import HttpAlertsReader

REPO = Path(__file__).resolve().parents[1]
SPLITS = REPO / "data/processed/hai/21.03"
WORK = REPO / "artifacts/replay"
REPLAY = REPO / "dashboard/replay"
PLANT = "hai-testbed"
ADDR = "127.0.0.1:8098"
AUTHOR = "example text, no model"
# What the console draws around an alarm (dashboard/src/lib/trend.ts).
TREND_BEFORE_MS = 10 * 60_000
TREND_AFTER_MS = 5 * 60_000
TREND_TAGS = 3
# The plant diagram needs every tag, not every second: the console takes a reading up to 15 s old as current.
SAMPLE_S = 10
TAGS_PER_REQUEST = 16


class WrittenAnswers:
    """Stands in for the three model calls: a plan made by code and an explanation read from a file."""

    model = AUTHOR

    def __init__(self, draft: dict[str, Any]) -> None:
        cause = draft["cause"]
        triage = Triage(cause_class=cause["class"], priority=draft["priority"], reason=cause["reasoning"])
        lookups = ("get_tag_metadata", "get_similar_incidents")
        plan = Plan(calls=[PlannedCall(tool=tool, tags=draft["tags"], process="none") for tool in lookups])
        self._answers = [triage.model_dump_json(), plan.model_dump_json(), json.dumps(draft)]

    def complete(self, system: str, user: str, schema: dict[str, Any], timeout_s: float) -> Completion:
        return Completion(text=self._answers.pop(0), usage=Usage())


def one_plant() -> Path:
    """The five test files as one split. They are the same testbed on different days of July 2020."""
    manifests = [json.loads((SPLITS / f"test{i}/manifest.json").read_text()) for i in range(1, 6)]
    split = WORK / "split"
    (split / "features").mkdir(parents=True, exist_ok=True)
    outputs = []
    for i in range(1, 6):
        name = f"features/part-{i:05d}.parquet"
        shutil.copy(SPLITS / f"test{i}/features/part-00000.parquet", split / name)
        body = (split / name).read_bytes()
        outputs.append({"path": name, "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body)})
    kept = {k: manifests[0][k] for k in ("schema_version", "dataset_version", "tags")}
    (split / "manifest.json").write_text(json.dumps({**kept, "split": "test1-5", "outputs": outputs}))
    return split


def service_config(split: Path) -> Path:
    config = json.loads((REPO / "artifacts/serving/hai-21.03-checks-alerts.json").read_text())
    store = WORK / "replay.db"
    for stale in WORK.glob("replay.db*"):
        stale.unlink()
    config |= {
        "http_addr": ADDR,
        "store_path": str(store),
        "routes": [],
        "tag_dictionary": str(REPO / "serve/alerts/configs/tags-hai.json"),
        "exit_when_done": False,
        # The test file with the attacks that play is 26 hours long.
        "history_s": 48 * 3600,
        "plants": [
            {"id": PLANT, "time_zone": "Asia/Seoul", "source": {"kind": "parquet", "split_dir": str(split)}}
        ],
    }
    path = WORK / "alerts.json"
    path.write_text(json.dumps(config, indent=1))
    return path


def wait_until_done(http: httpx2.Client, timeout_s: float = 300) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            plant = http.get("/plants").json()["plants"][0]
        except httpx2.HTTPError:
            plant = {"state": "starting"}
        if plant["state"] == "done":
            return plant
        if plant["state"].startswith("failed"):
            raise RuntimeError(plant["state"])
        time.sleep(1)
    raise TimeoutError("the alert service did not finish the recording")


def attacks(test: int) -> list[dict[str, Any]]:
    """The labelled attacks of one test file, named as in the dataset manual (A501, A502...)."""
    labels = pl.read_parquet(SPLITS / f"test{test}/labels/part-00000.parquet")
    runs = (
        labels.select(pl.col(labels.columns[0]).dt.epoch("ms").alias("ts"), pl.col("attack").cast(pl.Int8))
        .with_columns(run=pl.col("attack").rle_id())
        .filter(pl.col("attack") == 1)
        .group_by("run", maintain_order=True)
        .agg(start_ts_ms=pl.col("ts").min(), end_ts_ms=pl.col("ts").max())
        .drop("run")
    )
    return [{"id": f"A{test}{i:02d}", **row} for i, row in enumerate(runs.to_dicts(), 1)]


def overlaps(incident: dict[str, Any], attack: dict[str, Any]) -> bool:
    return incident["start_ts_ms"] <= attack["end_ts_ms"] and incident["end_ts_ms"] >= attack["start_ts_ms"]


def explain(incident_id: str, draft: dict[str, Any]) -> dict[str, Any]:
    prices = Prices(input=0, output=0, cache_read=0, cache_write=0, as_of="2026-12-21", source="no model")
    profile = ModelProfile(
        provider="openai_compatible", model=AUTHOR, max_output_tokens=1, timeout_s=10, prices=prices
    )
    agent = Agent(WrittenAnswers(draft), profile)
    copilot = Copilot(
        reader=HttpAlertsReader(f"http://{ADDR}", None, 10),
        agents={"triage": agent, "investigator": agent, "explainer": agent},
        prompts=load_prompts(),
        budget=Budget(),
        eval_reports={},
    )
    record = copilot.explain(incident_id)
    if record.outcome != "explained" or record.explanation is None:
        raise ValueError(f"{incident_id}: {record.fallback_reason} {record.validation_problems}")
    return record.explanation


def leading_tags(incident: dict[str, Any]) -> list[str]:
    leading = [e["event"].get("evidence", {}).get("top_tags", [])[:TREND_TAGS] for e in incident["events"]]
    return list(dict.fromkeys(t["tag"] for top in leading for t in top))


def held_readings(http: httpx2.Client, tags: list[str], span: dict[str, Any]) -> dict[str, Any]:
    """Every second from before to after an alarm or attack, as the service remembers it."""
    query = {
        "tags": ",".join(tags),
        "from_ts_ms": span["start_ts_ms"] - TREND_BEFORE_MS,
        "to_ts_ms": span["end_ts_ms"] + TREND_AFTER_MS,
        "max_points": 2000,
    }
    held = http.get(f"/plants/{PLANT}/history", params=query).raise_for_status().json()
    if held["step_s"] != 1 or held["start_ts_ms"] != query["from_ts_ms"]:
        raise ValueError(f"{span['id']}: the service does not hold every second around it")
    return held


def readings(
    http: httpx2.Client, span: dict[str, Any], leading: list[str], tags: list[str]
) -> dict[str, Any]:
    """The score and leading tags second by second; every tag at 4 significant digits each `SAMPLE_S`."""
    held = held_readings(http, leading, span)
    sampled = {}
    for i in range(0, len(tags), TAGS_PER_REQUEST):
        for t in held_readings(http, tags[i : i + TAGS_PER_REQUEST], span)["tags"]:
            sampled[t["tag"]] = [v if v is None else float(f"{v:.4g}") for v in t["max"][::SAMPLE_S]]
    return {
        "start_ts_ms": held["start_ts_ms"],
        "score": held["score"]["max"],
        "tags": {t["tag"]: t["max"] for t in held["tags"]},
        "sampled": sampled,
    }


def record(http: httpx2.Client) -> dict[str, Any]:
    plant = wait_until_done(http)
    listed = http.get("/incidents", params={"limit": 500}).json()
    if listed["next_cursor"] is not None:
        raise ValueError("more incidents than one page")
    incidents = [http.get(f"/incidents/{row['id']}").json() for row in listed["incidents"]]
    incidents.sort(key=lambda i: i["start_ts_ms"])
    labelled = attacks(5)
    earlier = [a for test in range(1, 5) for a in attacks(test)]
    history = [i for i in incidents if i["start_ts_ms"] < labelled[0]["start_ts_ms"]]
    # Earlier alarms get their verdict from the labels, because the copilot looks verdicts up.
    for incident in history:
        if not any(overlaps(incident, attack) for attack in earlier):
            raise ValueError(f"{incident['id']}: no labelled attack, so it cannot be judged real")
        body = {"operator": "HAI labels", "verdict": "real"}
        http.post(f"/incidents/{incident['id']}/resolve", json=body).raise_for_status()
    played = incidents[len(history) :]
    drafts = json.loads((REPLAY / "drafts.json").read_text())
    explanations = []
    for incident in played:
        start = datetime.fromtimestamp(incident["start_ts_ms"] / 1000, UTC)
        draft = drafts.pop(start.strftime("%Y-%m-%dT%H:%M:%SZ"))
        explanations.append(explain(incident["id"], draft))
    if drafts:
        raise ValueError(f"drafts for alarms that did not happen: {sorted(drafts)}")
    tags = http.get(f"/plants/{PLANT}/tags").json()["tags"]
    names = [t["tag"] for t in tags]
    missed = [a for a in labelled if not any(overlaps(i, a) for i in played)]
    around = [(i, leading_tags(i)) for i in played] + [(a, []) for a in missed]
    around.sort(key=lambda pair: pair[0]["start_ts_ms"])
    return {
        "plant": {k: plant[k] for k in ("id", "model", "line", "time_zone")},
        "tags": tags,
        "sample_s": SAMPLE_S,
        "attacks": labelled,
        "incidents": incidents,
        "readings": [readings(http, span, leading, names) for span, leading in around],
        "explanations": explanations,
    }


def main() -> None:
    config = service_config(one_plant())
    service = subprocess.Popen([REPO / "bin/alerts", "serve", "-config", config])
    try:
        with httpx2.Client(base_url=f"http://{ADDR}", timeout=30) as http:
            recording = record(http)
    finally:
        service.terminate()
        service.wait()
    out = REPLAY / "recording.json"
    out.write_text(json.dumps(recording, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(f"{out}: {len(recording['incidents'])} alarms, {len(recording['attacks'])} attacks")


if __name__ == "__main__":
    main()
