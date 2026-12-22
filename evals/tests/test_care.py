"""ADR 0026: the wind turbine test on hand-worked cases and on a small synthetic archive in CARE's layout."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

import grid_evals.care as care
from grid_evals.care import CarePlan, Outcome, Scored, choose_k, counter_alarm, measure, outcome, run_care
from grid_evals.care_data import Event, load_machine, read_events

TRAIN, PREDICTION = 2400, 600
FAULT = (TRAIN + 200, TRAIN + 500)
START = datetime(2020, 1, 1)
DETECTORS = {"pca": Path("model/configs/pca.yaml"), "zscore": Path("model/configs/zscore.yaml")}


def _stamp(row: int) -> str:
    return (START + timedelta(minutes=10 * row)).strftime("%Y-%m-%d %H:%M:%S")


def _turbine(seed: int, fault: bool, shift: float = 0.0) -> str:
    """Wind drives power and a bearing temperature; in a fault the temperature leaves the pattern."""
    rng = np.random.default_rng(seed)
    n = TRAIN + PREDICTION
    wind = 8 + 3 * np.sin(np.arange(n) / 50) + rng.normal(0, 0.3, n)
    temperature = 40 + 2 * wind + rng.normal(0, 0.3, n)
    if fault:
        temperature[FAULT[0] : FAULT[1] + 1] += 15
    temperature[TRAIN:] += shift
    angle = rng.uniform(0, 360, n)
    status = np.where(np.arange(n) % 97 == 0, 4, 0)
    out = io.StringIO()
    out.write(
        "time_stamp;asset_id;id;train_test;status_type_id;wind_speed_1_avg;wind_speed_1_max;"
        "sensor_2_avg;sensor_3;sensor_4_avg\n"
    )
    for i in range(n):
        part = "train" if i < TRAIN else "prediction"
        out.write(
            f"{_stamp(i)};{seed % 3};{i};{part};{status[i]};{wind[i]:.4f};99;"
            f"{temperature[i]:.4f};{angle[i]:.2f};{i}\n"
        )
    return out.getvalue()


def _archive(path: Path, shift: float = 0.0) -> Path:
    described = (
        "sensor_name;statistics_type;description;unit;is_angle;is_counter\n"
        "wind_speed_1;maximum,average;Wind;m/s;False;False\n"
        "sensor_2;average;Bearing;C;False;False\n"
        "sensor_3;average;Nacelle;deg;True;False\n"
        "sensor_4;average;Energy;kWh;False;True\n"
    )
    with zipfile.ZipFile(path, "w") as z:
        for f, farm in enumerate("ABC"):
            root = f"CARE_To_Compare/Wind Farm {farm}"
            z.writestr(f"{root}/feature_description.csv", described)
            rows = ["asset;event_id;event_label;event_start;event_start_id;event_end;event_end_id"]
            for i in range(4):
                event_id = 10 * f + i
                fault = i % 2 == 0
                z.writestr(f"{root}/datasets/{event_id}.csv", _turbine(event_id, fault, shift))
                rows.append(
                    f"{event_id % 3};{event_id};{'anomaly' if fault else 'normal'};"
                    f"{_stamp(FAULT[0])};{FAULT[0]};{_stamp(FAULT[1])};{FAULT[1]}"
                )
            z.writestr(f"{root}/event_info.csv", "\n".join(rows) + "\n")
    return path


def _plan(tmp_path: Path, archive: Path) -> CarePlan:
    return CarePlan(
        name="care-test",
        dataset_version="test",
        archive=archive,
        archive_md5=hashlib.md5(archive.read_bytes(), usedforsecurity=False).hexdigest(),
        detectors=DETECTORS,
        hai_frozen=Path("evals/frozen/hai-21.03.json"),
        development_farm="A",
        heldout_farms=["B", "C"],
        results_dir=tmp_path / "results",
        bootstrap_resamples=1000,
        workers=2,
    )


def _scored(flags: np.ndarray) -> Scored:
    n = flags.size
    return Scored("B", 1, 5, np.arange(n), np.arange(n) / 6, {"pca": flags.astype(np.float64)}, {}, 0)


def test_counter_alarm_starts_at_72_and_clears_at_zero() -> None:
    flags = np.array([True] * 80 + [False] * 100)
    alarm = counter_alarm(flags)
    assert np.flatnonzero(alarm).tolist() == list(range(71, 159))  # 80 up at row 79, back at 0 on row 159


def test_counter_ignores_scattered_flags() -> None:
    assert not counter_alarm(np.arange(1000) % 2 == 0).any()


def test_outcome_on_a_fault() -> None:
    flags = np.zeros(1000, dtype=np.bool_)
    flags[100:110] = True  # false alarm
    flags[600:700] = True  # inside the window
    flags[900:950] = True  # after the fault: neither caught nor false
    event = Event(fault=True, first_id=500, last_id=799, end_hours=799 / 6)
    got = outcome(_scored(flags), event, "pca", 0.5, care.SHIPPED)
    assert (got.alarmed, got.already_on, got.false_alarms) == (True, False, 1)
    assert got.normal_days == pytest.approx(500 / 144)
    assert got.warning_hours == pytest.approx(199 / 6)
    # tp 100, fn 200, fp 60
    assert got.coverage == pytest.approx(125 / (125 + 50 + 60))
    retimed = outcome(_scored(flags), event, "pca", 0.5, care.RETIMED)
    assert retimed.warning_hours == pytest.approx((799 - 671) / 6)
    assert retimed.false_alarms == 0


def test_alarm_running_into_the_window_is_caught_marked_and_false() -> None:
    flags = np.zeros(1000, dtype=np.bool_)
    flags[450:510] = True
    event = Event(fault=True, first_id=500, last_id=799, end_hours=799 / 6)
    got = outcome(_scored(flags), event, "pca", 0.5, care.SHIPPED)
    assert (got.alarmed, got.already_on, got.false_alarms) == (True, True, 1)


def test_every_alarm_on_a_normal_dataset_is_false() -> None:
    flags = np.zeros(1000, dtype=np.bool_)
    flags[600:700] = flags[900:950] = True
    got = outcome(_scored(flags), Event(False, 500, 799, 0.0), "pca", 0.5, care.SHIPPED)
    assert (got.alarmed, got.false_alarms, got.warning_hours) == (True, 2, None)
    assert got.accuracy == pytest.approx(0.85)


def test_earliness_weights_the_first_half_fully() -> None:
    event = Event(True, 0, 100, 0.0)
    early, late = np.zeros(101, dtype=np.bool_), np.zeros(101, dtype=np.bool_)
    early[:51] = True
    late[51:] = True
    weights = 51 + sum(2 * (1 - i / 100) for i in range(51, 101))
    first = outcome(_scored(early), event, "pca", 0.5, care.SHIPPED).earliness
    second = outcome(_scored(late), event, "pca", 0.5, care.SHIPPED).earliness
    assert first == pytest.approx(51 / weights)
    assert first + second == pytest.approx(1.0)


def _result(fault: bool, detected: bool, accuracy: float = 1.0) -> Outcome:
    return Outcome("B", 1, 1, fault, detected, False, None, 0, 30.0, detected, 0.5, 0.5, accuracy)


def test_care_score_by_hand() -> None:
    items = [_result(True, True), _result(True, False), _result(False, False, 0.9), _result(False, True, 0.7)]
    got = measure(items)
    reliability = 1.25 / (1.25 + 0.25 + 1)
    assert got.care == pytest.approx((0.5 + 0.5 + reliability + 2 * 0.8) / 5)
    assert got.gap == 0.0
    assert measure([_result(True, True), _result(False, True, 0.3)]).care == pytest.approx(0.3)
    assert measure([_result(True, False), _result(False, False)]).care == 0.0


def test_choose_k_keeps_the_budget_when_it_can() -> None:
    rows = 4320
    quiet, broken = np.full(rows, 0.1), np.full(rows, 0.1)
    quiet[::400] = 3.0
    quiet[1000:1200] = 1.5  # a day and a half above low lines: a false alarm there
    broken[2000:2600] = 6.0
    scored = [
        Scored("A", i, i, np.arange(rows), np.arange(rows) / 6, {"pca": s}, {}, 0)
        for i, s in enumerate((broken, quiet))
    ]
    events = {0: Event(True, 2000, 2700, 450.0), 1: Event(False, 2000, 2700, 450.0)}
    choice = choose_k(scored, events, "pca", np.geomspace(0.5, 8, 64))
    assert choice.within_budget
    assert 3.0 < choice.k < 6.0


def test_loader_drops_counters_and_abnormal_rows_and_splits_angles(tmp_path: Path) -> None:
    m = load_machine(_archive(tmp_path / "a.zip"), "B", 10)
    assert m.tags == ["wind_speed_1_avg", "sensor_2_avg", "sensor_3_sin", "sensor_3_cos"]
    assert m.row_id.min() >= TRAIN
    assert not (m.row_id % 97 == 0).any()
    assert m.train.shape == (TRAIN - len(range(0, TRAIN, 97)), 4)


def test_a_status_written_from_the_fault_log_is_ignored_in_prediction(tmp_path: Path) -> None:
    m = load_machine(_archive(tmp_path / "a.zip"), "A", 0, live_status=False)
    assert m.row_id.tolist() == list(range(TRAIN, TRAIN + PREDICTION))
    assert m.train.shape[0] == TRAIN - len(range(0, TRAIN, 97))


def test_prediction_rows_cannot_change_the_fit(tmp_path: Path) -> None:
    """Changing later prediction rows must not move earlier scores, and must show in the later ones."""
    m = load_machine(_archive(tmp_path / "a.zip"), "B", 11)
    whole = care.score_machine(m, DETECTORS)
    broken = m.prediction.copy()
    broken[100:] += 50
    changed = care.score_machine(replace(m, prediction=broken), DETECTORS)
    for d in DETECTORS:
        np.testing.assert_array_equal(changed.scores[d][:100], whole.scores[d][:100])
        assert changed.scores[d][-1] > whole.scores[d][-1]


def test_run_freezes_before_heldout_labels_and_runs_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = _plan(tmp_path, _archive(tmp_path / "care.zip"))
    seen: list[tuple[str, bool]] = []

    def spy(path: Path, farm: str) -> dict[int, Event]:
        seen.append((farm, any((tmp_path / "runs").rglob("frozen.json"))))
        return read_events(path, farm)

    monkeypatch.setattr(care, "read_events", spy)
    out = run_care(plan, tmp_path / "runs")
    assert seen == [("A", False), ("A", True), ("B", True), ("C", True)]
    report = json.loads((out / "report.json").read_text())
    headline = report["piles"]["heldout"][care.RETIMED]["pca"]
    assert (headline["faults_caught"], headline["faults"]) == (4, 4)
    assert headline["normals_alarmed"] == 0
    assert "Held-out farms, pooled" in (plan.results_dir / "care-test.md").read_text()
    with pytest.raises(RuntimeError, match="spent"):
        run_care(plan, tmp_path / "runs")

    before = (out / "report.json").read_text()
    (out / "report.json").unlink()
    care.report_care(plan, out)
    assert (out / "report.json").read_text() == before
    (out / "frozen.json").write_text((out / "frozen.json").read_text().replace('"k"', '"k" '))
    with pytest.raises(RuntimeError, match="spent"):
        care.report_care(plan, out)


def test_a_dataset_with_no_usable_prediction_rows_counts_as_missed(tmp_path: Path) -> None:
    m = load_machine(_archive(tmp_path / "a.zip"), "B", 10)
    empty = replace(m, prediction=m.prediction[:0], row_id=m.row_id[:0], hours=m.hours[:0])
    got = outcome(care.score_machine(empty, DETECTORS), Event(True, *FAULT, 0.0), "pca", 1.0, care.RETIMED)
    assert (got.alarmed, got.accuracy, got.normal_days) == (False, None, 0.0)
    with pytest.raises(ValueError, match="usable training rows"):
        care.score_machine(replace(m, train=m.train[:160]), DETECTORS)


def test_wrong_archive_is_refused(tmp_path: Path) -> None:
    plan = _plan(tmp_path, _archive(tmp_path / "care.zip"))
    with pytest.raises(ValueError, match="MD5"):
        run_care(plan.model_copy(update={"archive_md5": "0" * 32}), tmp_path / "runs")
