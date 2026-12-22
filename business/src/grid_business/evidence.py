"""The detector results the business case rests on, read from the committed eval reports (never typed in)."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[3]
RESULTS = REPO / "evals" / "results"
CHAMPION = "pca"


@dataclass(frozen=True)
class Interval:
    value: float
    lo: float
    hi: float


@dataclass(frozen=True)
class DetectorRun:
    run_id: str
    attacks: int
    caught: int
    false_alarms: int
    normal_days: float
    catch_rate: Interval
    false_alarms_per_day: Interval
    median_ttd_s: Interval
    etapr_f1: Interval


def _interval(raw: dict[str, float]) -> Interval:
    return Interval(raw["value"], raw["lo"], raw["hi"])


def load(report: str, pile: str) -> DetectorRun:
    raw: dict[str, Any] = json.loads((RESULTS / report).read_text())
    if raw["champion"] != CHAMPION:
        raise ValueError(f"{report} crowns {raw['champion']}, the business case is written for {CHAMPION}")
    return _run(raw["run_id"], raw["piles"][pile][CHAMPION])


def load_recalibrated() -> DetectorRun:
    """ADR 0012: the 23.05 alarm line tuned to the site with every labelled attack of the other test file."""
    raw: dict[str, Any] = json.loads((RESULTS / "hai-23.05-recal.json").read_text())
    return _run(raw["run_id"], raw["points"]["n=all"]["pooled"][CHAMPION])


def _run(run_id: str, scores: dict[str, Any]) -> DetectorRun:
    return DetectorRun(
        run_id=run_id,
        attacks=scores["events"],
        caught=scores["events_caught"],
        false_alarms=scores["false_alarms"],
        normal_days=scores["normal_days"],
        catch_rate=_interval(scores["event_recall"]),
        false_alarms_per_day=_interval(scores["false_alarms_per_day"]),
        median_ttd_s=_interval(scores["median_ttd_s"]),
        etapr_f1=_interval(scores["etapr_f1"]),
    )


@dataclass(frozen=True)
class FaultTest:
    """Alarms before real turbine faults or stops, and in comparable periods of healthy turbines."""

    run_id: str
    faults: int
    faults_alarmed: int
    healthy: int
    healthy_alarmed: int
    gap_low: float  # lower 95% bound of the difference between the two shares


def load_turbine_faults() -> FaultTest:
    """ADR 0026: the champion, its alarm rule retimed for 10-minute data, on wind farms it had not seen."""
    raw: dict[str, Any] = json.loads((RESULTS / "care-v6.json").read_text())
    scores = raw["piles"]["heldout"]["retimed"][CHAMPION]
    return FaultTest(
        run_id=raw["run_id"],
        faults=scores["faults"],
        faults_alarmed=scores["faults_caught"],
        healthy=scores["normals"],
        healthy_alarmed=scores["normals_alarmed"],
        gap_low=scores["ci95"]["gap"][0],
    )


def load_turbine_stops() -> FaultTest:
    """ADR 0027: the sibling comparison (arm C) before long stops, each matched to a healthy twin."""
    raw: dict[str, Any] = json.loads((RESULTS / "hot-v2.json").read_text())
    arm = raw["arms"]["C"]
    [claim] = [c for c in raw["claims"] if c["text"].startswith("C alarms before real stops")]
    return FaultTest(
        run_id=raw["run_id"],
        faults=raw["pairs"],
        faults_alarmed=arm["run_ups_alarmed"],
        healthy=raw["pairs"],
        healthy_alarmed=arm["twins_alarmed"],
        gap_low=claim["ci95"][0],
    )


@dataclass(frozen=True)
class Evidence:
    """The held-out result on the release the rules were tuned on, the two one-shot exams since, the later
    attempt to tune the last one to its site, and the two tests on real turbines."""

    home: DetectorRun
    exam_2204: DetectorRun
    exam_2305: DetectorRun
    recal_2305: DetectorRun
    turbine_faults: FaultTest
    turbine_stops: FaultTest

    @property
    def exams(self) -> tuple[DetectorRun, DetectorRun]:
        return (self.exam_2204, self.exam_2305)

    @property
    def exam_attacks(self) -> int:
        return sum(r.attacks for r in self.exams)

    @property
    def exam_caught(self) -> int:
        return sum(r.caught for r in self.exams)

    @property
    def exam_catch_rate(self) -> float:
        return self.exam_caught / self.exam_attacks

    @property
    def exam_false_alarms_per_day(self) -> float:
        return sum(r.false_alarms for r in self.exams) / sum(r.normal_days for r in self.exams)


def committed() -> Evidence:
    return Evidence(
        home=load("hai-21.03-validation.json", "heldout"),
        exam_2204=load("hai-22.04-layered-exam.json", "exam"),
        exam_2305=load("hai-23.05-exam.json", "exam"),
        recal_2305=load_recalibrated(),
        turbine_faults=load_turbine_faults(),
        turbine_stops=load_turbine_stops(),
    )
