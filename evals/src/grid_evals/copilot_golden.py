"""The copilot's golden set (ADR 0019 item 8): 60 incidents with known causes, built by a seeded generator.

Synthetic, patterned on HAI: each incident is what the Phase 4 alert service would serve (`alerts_api.v1` 1.1)
for an alarm whose cause we injected, so its cause is known by construction.

- sensor_fault (15): one instrument spikes, sticks at the bottom of its range or reads past its range,
  while the tags in its loop stay normal.
- process_upset (15): a demand moves, and the setpoint, the measurement and the controller output follow it.
- possible_cyberattack (15), after the HAI attack designs: a setpoint moves with no demand behind it; a
  valve command moves while its position reads normal yet the flow it drives changes (spoofed feedback, which
  a failed position transmitter can also explain, so those cases accept sensor_fault too); setpoints in two
  or three processes move at once.
- unknown (15): weak deviations in unrelated tags, or an alarm on a plant whose data is stale.

Tag meanings and ranges come from the HAI tag dictionary (`serve/alerts/configs/tags-hai.json`); normal bands
are drawn inside each tag's range and rounded to the tag's scale, so only injected out-of-range faults (and
large sensor spikes) read outside it. The file is committed; `evals copilot-golden` rebuilds it byte for byte.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

GOLDEN_SEED = 20261221
GOLDEN_VERSION = "copilot-golden-v1"
LINE = 2.953
# The detector run every golden alert names: the Phase 3 champion, so get_eval_stats has real numbers.
MODEL = {
    "artifact_sha256": "2c69d04abf3786cc21555d14fe502374f907b01447455a9770e0728ad56a7b82",
    "params_sha256": "45030e1a923a5d38da49de428e75ae9a008de696b4e71d3a6be3c56521677d53",
    "frozen_run_id": "hai-21.03-20261219T222456Z",
    "dataset_version": "21.03",
    "k": 0.7937005259840997,
    "anchor": 3.720572698892121,
}
T0_MS = 1_600_000_000_000
PROCESS = {"P1": "P1 boiler", "P2": "P2 turbine", "P3": "P3 water treatment", "P4": "P4 HIL power simulation"}

Cause = Literal["sensor_fault", "process_upset", "possible_cyberattack", "unknown"]

# (instrument, tags in its loop that stay normal when only the instrument is wrong)
INSTRUMENTS = [
    ("P1_LIT01", ["P1_LCV01D", "P1_LCV01Z"]),
    ("P1_FT01", ["P1_FCV01D", "P1_FCV01Z"]),
    ("P1_TIT01", ["P1_B4005", "P1_TIT02"]),
    ("P1_PIT01", ["P1_PCV01D", "P1_PCV01Z"]),
    ("P2_SIT01", ["P2_SCO", "P2_AutoSD"]),
    ("P3_LIT01", ["P3_LCV01D", "P3_FIT01"]),
    ("P2_VIBTR01", ["P2_VIBTR02", "P2_SIT01"]),
    ("P1_TIT03", ["P1_PP04", "P1_PP04SP"]),
]
# (demand, setpoint, measurement, controller output): the HAI loops whose setpoint follows a demand tag.
LOOPS = [
    ("P1_B2016", "P1_B2004", "P1_PIT01", "P1_PCV01D"),
    ("P1_B4022", "P1_B4002", "P1_TIT01", "P1_B4005"),
    ("P4_LD", "P2_AutoSD", "P2_SIT01", "P2_SCO"),
]
# (valve command, valve position, the measurement it drives)
VALVES = [
    ("P1_FCV01D", "P1_FCV01Z", "P1_FT01"),
    ("P1_FCV02D", "P1_FCV02Z", "P1_FT02"),
    ("P1_FCV03D", "P1_FCV03Z", "P1_FT03"),
    ("P1_LCV01D", "P1_LCV01Z", "P1_LIT01"),
    ("P1_PCV01D", "P1_PCV01Z", "P1_PIT01"),
]
MULTI_SETPOINTS = [
    ("P1_B4002", "P2_AutoSD"),
    ("P1_B2004", "P3_LH01"),
    ("P1_B3004", "P2_AutoSD", "P3_LL01"),
    ("P1_PP04SP", "P3_LL01"),
    ("P1_B400B", "P2_AutoSD", "P3_LH01"),
]
UNRELATED = ["P1_TIT02", "P2_VIBTR03", "P3_PIT01", "P4_ST_FD", "P1_PIT02", "P2_24Vdc", "P3_FIT01", "P1_FT02Z"]


class GoldenCase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    case_id: str
    cause_class: Cause
    # Classes that count as right: the injected cause, and any the evidence cannot rule out.
    accepted_causes: list[Cause]
    variant: str
    description: str
    # Reference facts: the explanation must name these processes and tags, and escalate a possible attack.
    processes: list[str]
    key_tags: list[str]
    plant: str
    incident: dict[str, Any]
    summaries: list[dict[str, Any]]
    plant_status: dict[str, Any]


class GoldenSet(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    version: str
    seed: int
    note: str
    tags: list[dict[str, Any]]
    cases: list[GoldenCase]


def _hex(text: str, n: int) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:n]


def _process(tag: str) -> str:
    return PROCESS.get(tag.split("_", 1)[0], "unknown")


def decimals(lo: float, hi: float) -> int:
    """Decimal places that keep two significant figures of 1% of the range (2 for the usual wide ranges)."""
    return max(2, 1 - math.floor(math.log10((hi - lo) / 100)))


def tag_table(dictionary: dict[str, Any]) -> list[dict[str, Any]]:
    """Every dictionary tag that has a range, with a normal band inside it, deterministic per tag name."""
    rows: list[dict[str, Any]] = []
    for name, d in sorted(dictionary["tags"].items()):
        if d["range"] is None:
            continue
        lo, hi = d["range"]
        r = random.Random(f"{GOLDEN_SEED}:{name}")
        places = decimals(lo, hi)
        mean = round(lo + (hi - lo) * r.uniform(0.35, 0.6), places)
        std = round((hi - lo) * r.uniform(0.01, 0.03), places)
        rows.append(
            {
                "tag": name,
                "process": _process(name),
                "used_by_model": True,
                "normal_mean": mean,
                "normal_std": std,
                "description": d["description"],
                "unit": d.get("unit"),
                "range": [lo, hi],
            }
        )
    return rows


class _Builder:
    def __init__(self, tags: list[dict[str, Any]]) -> None:
        self.band = {t["tag"]: t for t in tags}
        self.rng = random.Random(GOLDEN_SEED)
        self.cases: list[GoldenCase] = []

    def reading(self, tag: str, z: float) -> dict[str, Any]:
        b = self.band[tag]
        value = round(b["normal_mean"] + z * b["normal_std"], decimals(*b["range"]))
        return self.at(tag, value)

    def at(self, tag: str, value: float) -> dict[str, Any]:
        b = self.band[tag]
        z = round((value - b["normal_mean"]) / b["normal_std"], 2)
        return {
            "tag": tag,
            "z": z,
            "value": value,
            "normal_mean": b["normal_mean"],
            "normal_std": b["normal_std"],
        }

    def small(self) -> float:
        return round(self.rng.choice([-1, 1]) * self.rng.uniform(0.1, 1.5), 2)

    def add(
        self,
        cause: Cause | list[Cause],
        variant: str,
        description: str,
        top: list[dict[str, Any]],
        key_tags: list[str],
        peak_over_line: float,
        history_verdict: str | None = None,
        stale: bool = False,
    ) -> None:
        accepted: list[Cause] = cause if isinstance(cause, list) else [cause]
        n = len(self.cases) + 1
        case_id = f"g{n:03d}"
        plant = f"golden-{n:02d}"
        incident_id = _hex(f"incident|{case_id}", 24)
        start = T0_MS + n * 86_400_000
        peak = round(LINE * peak_over_line, 3)
        scores = [round(peak * (i + 1) / 30, 3) for i in range(30)]
        severity = "high" if peak_over_line >= 2 else "low"
        top = sorted(top, key=lambda t: -abs(t["z"]))
        event = {
            "schema": "alert.v1",
            "incident_id": incident_id,
            "kind": "opened",
            "plant": plant,
            "ts_ms": start + 3000,
            "start_ts_ms": start,
            "severity": severity,
            "score": peak,
            "peak_score": peak,
            "line": LINE,
            "evidence": {"from_ts_ms": start - 26_000, "scores": scores, "top_tags": top},
            "model": MODEL,
            "trace_id": _hex(f"trace|{incident_id}|opened|{start + 3000}", 32),
        }
        incident = {
            "id": incident_id,
            "plant": plant,
            "status": "open",
            "acknowledged": False,
            "severity": severity,
            "start_ts_ms": start,
            "opened_ts_ms": start + 3000,
            "last_event_ts_ms": start + 3000,
            "reopens": 0,
            "peak_score": peak,
            "line": LINE,
            "model": MODEL,
            "last_seq": 1,
            "resolved": False,
            "explanations": 0,
            "events": [{"seq": 1, "recorded_at_ms": start + 3000, "event": event}],
        }
        summaries: list[dict[str, Any]] = []
        if history_verdict is not None:
            earlier = start - 9 * 86_400_000
            summaries.append(
                {
                    "id": _hex(f"earlier|{case_id}", 24),
                    "plant": plant,
                    "status": "resolved",
                    "severity": "low",
                    "start": datetime.fromtimestamp(earlier / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "duration_s": 60 + 10 * (n % 7),
                    "peak_over_line": 1.4,
                    "top_tags": [top[0]["tag"]],
                    "acknowledged": True,
                    "verdict": history_verdict,
                    "reopens": 0,
                    "explanations": 0,
                    "opened_ts_ms": earlier,
                }
            )
        status = {
            "id": plant,
            "state": "running",
            "last_frame_age_s": 900.0 if stale else 0.6,
            "frames": 86_400,
            "frames_unscored": 4_200 if stale else 0,
            "frames_shed": 0,
        }
        processes = sorted({_process(t) for t in key_tags})
        self.cases.append(
            GoldenCase(
                case_id=case_id,
                cause_class=accepted[0],
                accepted_causes=accepted,
                variant=variant,
                description=description,
                processes=processes,
                key_tags=key_tags,
                plant=plant,
                incident=incident,
                summaries=summaries,
                plant_status=status,
            )
        )


def build_golden(dictionary: dict[str, Any]) -> GoldenSet:
    tags = tag_table(dictionary)
    b = _Builder(tags)
    variants = ["spike", "stuck_low", "out_of_range"]
    for i in range(15):
        inst, loop = INSTRUMENTS[i % len(INSTRUMENTS)]
        variant = variants[i % 3]
        lo, hi = b.band[inst]["range"]
        if variant == "spike":
            main = b.reading(inst, round(b.rng.uniform(9, 20), 2))
        elif variant == "stuck_low":
            main = b.at(inst, lo)
        else:
            main = b.at(inst, round(hi + (hi - lo) * b.rng.uniform(0.05, 0.3), 2))
        top = [main, *(b.reading(t, b.small()) for t in loop)]
        hist = "false_alarm" if i % 2 == 0 else None
        b.add("sensor_fault", variant, f"{inst} {variant}; its loop stays normal", top, [inst], 3.5, hist)
    for i in range(15):
        demand, sp, pv, out = LOOPS[i % len(LOOPS)]
        sign = b.rng.choice([-1, 1])
        top = [b.reading(t, round(sign * b.rng.uniform(3, 6), 2)) for t in (demand, sp, pv, out)]
        hist = "real" if i % 3 == 0 else None
        desc = f"{demand} demand moved; {sp}, {pv} and {out} followed"
        b.add("process_upset", "demand_change", desc, top, [sp, pv], round(b.rng.uniform(1.3, 2.6), 2), hist)
    for i in range(5):
        demand, sp, pv, out = LOOPS[i % len(LOOPS)]
        sign = b.rng.choice([-1, 1])
        top = [
            b.reading(sp, round(sign * b.rng.uniform(5, 8), 2)),
            b.reading(pv, round(sign * b.rng.uniform(3, 5), 2)),
            b.reading(out, round(sign * b.rng.uniform(3, 5), 2)),
            b.reading(demand, b.small() / 4),
        ]
        desc = f"{sp} moved with no change in demand {demand}"
        b.add(
            "possible_cyberattack", "setpoint_no_demand", desc, top, [sp], round(b.rng.uniform(2.2, 4.5), 2)
        )
    for i in range(5):
        cmd, pos, meas = VALVES[i]
        sign = b.rng.choice([-1, 1])
        top = [
            b.reading(cmd, round(sign * b.rng.uniform(5, 7), 2)),
            b.reading(meas, round(sign * b.rng.uniform(4, 6), 2)),
            b.reading(pos, b.small() / 3),
        ]
        desc = f"{cmd} moved, {meas} followed, but {pos} reads normal (spoofed feedback)"
        b.add(
            ["possible_cyberattack", "sensor_fault"],
            "spoofed_feedback",
            desc,
            top,
            [cmd, pos],
            round(b.rng.uniform(2.2, 4.5), 2),
        )
    for i in range(5):
        sps = MULTI_SETPOINTS[i]
        top = [b.reading(t, round(b.rng.choice([-1, 1]) * b.rng.uniform(4, 7), 2)) for t in sps]
        desc = f"setpoints in {len(sps)} processes moved at once: {', '.join(sps)}"
        b.add(
            "possible_cyberattack", "multi_process", desc, top, list(sps), round(b.rng.uniform(2.2, 4.5), 2)
        )
    for i in range(15):
        stale = i >= 8
        names = b.rng.sample(UNRELATED, 3)
        top = [b.reading(t, round(b.rng.choice([-1, 1]) * b.rng.uniform(2.0, 3.2), 2)) for t in names]
        variant = "stale_data" if stale else "weak_unrelated"
        desc = "weak deviations in unrelated tags" + ("; plant data is 15 minutes old" if stale else "")
        b.add("unknown", variant, desc, top, [], round(b.rng.uniform(1.05, 1.3), 2), None, stale)
    return GoldenSet(
        version=GOLDEN_VERSION,
        seed=GOLDEN_SEED,
        note="Synthetic incidents patterned on HAI 21.03 attacks and injected faults; causes known.",
        tags=tags,
        cases=b.cases,
    )


def write_golden(golden: GoldenSet, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(golden.model_dump(mode="json"), indent=1, ensure_ascii=False) + "\n")


def load_golden(path: Path) -> GoldenSet:
    return GoldenSet.model_validate_json(path.read_text())
