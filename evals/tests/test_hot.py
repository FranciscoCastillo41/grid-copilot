"""ADR 0027 on made-up turbines: siblings, relearning, the guard, and the rules for stops and healthy time."""

from __future__ import annotations

import subprocess
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from grid_evals import hot, pipeline
from grid_evals.cli import app
from grid_evals.hot import Stop
from grid_evals.hot_data import (
    RUNNING,
    TABLES,
    Alarm,
    BoolArray,
    Farm,
    FloatArray,
    IntArray,
    alarm_log,
    downtime,
    fields,
    ingest,
    limits,
    load,
)
from grid_evals.hot_models import (
    DAY,
    YEAR,
    ArmScores,
    Copy,
    Inputs,
    Notice,
    relearning_arm,
    sibling_median,
    split_window,
    static_arms,
)

TURBINES = 5
TRAIN = slice(0, YEAR)
# 30-day "months" after the training year, enough for the guarded window to fill and then watch a ramp.
MONTHS = [YEAR + 30 * DAY * m for m in range(11)]
SIBLINGS: IntArray = np.array([[j for j in range(TURBINES) if j != i] for i in range(TURBINES)])


@pytest.fixture(scope="module")
def farm() -> Inputs:
    """Two temperatures that follow two inputs, plus a season that every turbine shares."""
    rng = np.random.default_rng(0)
    rows = MONTHS[-1]
    x = rng.normal(size=(rows, TURBINES, 2))
    season = np.sin(2 * np.pi * np.arange(rows) / YEAR)[:, None]
    y = np.stack([50 + 5 * x[:, :, 0] + 2 * season, 40 + 3 * x[:, :, 1] + 2 * season], axis=2)
    y += rng.normal(scale=0.5, size=y.shape)
    return Inputs(x.astype(np.float32), y.astype(np.float32), SIBLINGS)


def shifted(data: Inputs, turbines: list[int], degrees: float) -> Inputs:
    y = data.y.copy()
    y[YEAR:, turbines] += degrees
    return Inputs(data.x, y, data.siblings)


def level(scores: FloatArray) -> float:
    return float(np.nanmedian(scores[YEAR:]))


def test_farm_wide_drift_cancels_between_siblings_and_one_turbines_does_not(farm: Inputs) -> None:
    usual = static_arms(farm, [], TRAIN)
    everyone = static_arms(shifted(farm, list(range(TURBINES)), 4.0), [], TRAIN)
    one = static_arms(shifted(farm, [2], 4.0), [], TRAIN)
    assert level(everyone["C"].base[:, 2]) == pytest.approx(level(usual["C"].base[:, 2]), rel=0.02)
    assert level(everyone["B"].base[:, 2]) > 1.3 * level(usual["B"].base[:, 2])
    assert level(one["C"].base[:, 2]) > 3 * level(usual["C"].base[:, 2])


@pytest.mark.parametrize("budget", [None, 2.0])
def test_a_future_row_cannot_change_an_earlier_score(farm: Inputs, budget: float | None) -> None:
    cut = MONTHS[5] + 10 * DAY
    x, y = farm.x.copy(), farm.y.copy()
    x[cut:], y[cut:] = 9.0, -9.0
    tampered = Inputs(x, y, farm.siblings)
    a = relearning_arm(farm, [], TRAIN, MONTHS, budget).base
    b = relearning_arm(tampered, [], TRAIN, MONTHS, budget).base
    np.testing.assert_array_equal(a[:cut], b[:cut])
    for name, arm in static_arms(farm, [], TRAIN).items():
        np.testing.assert_array_equal(arm.base[:cut], static_arms(tampered, [], TRAIN)[name].base[:cut])


def test_naive_relearning_absorbs_a_slow_ramp_that_the_guard_reports(farm: Inputs) -> None:
    copy = Copy(turbine=1, target=0, size=6.0, start=MONTHS[2], stop=MONTHS[2] + 180 * DAY)
    static = static_arms(farm, [copy], TRAIN)["C"]
    naive = relearning_arm(farm, [copy], TRAIN, MONTHS, None)
    guarded = relearning_arm(farm, [copy], TRAIN, MONTHS, 1.0)
    late = slice(-20 * DAY, None)
    assert np.nanmedian(naive.copies[0][late]) < 0.7 * np.nanmedian(static.copies[0][late])
    assert [n.targets for n in guarded.copy_notices[0]][:1] == [(0,)]
    assert guarded.copy_notices[0][0].turbine == 1
    assert guarded.notices == []


def test_the_guard_waits_a_month_then_learns_what_the_person_accepted(farm: Inputs) -> None:
    changed = shifted(farm, [3], 4.0)
    arm = relearning_arm(changed, [], TRAIN, MONTHS, 1.0)
    rows = [n.row for n in arm.notices if n.turbine == 3]
    assert rows, "a lasting change must raise a notice"
    before = np.nanmedian(arm.base[rows[0] : rows[0] + 30 * DAY, 3])
    after = np.nanmedian(arm.base[MONTHS[-2] :, 3])
    assert after < before  # accepted, so the new level is becoming normal


def test_a_copy_without_a_fault_scores_like_its_turbine(farm: Inputs) -> None:
    copy = Copy(turbine=0, target=1, size=0.0, start=MONTHS[1] + 5 * DAY, stop=MONTHS[4] + 7 * DAY)
    arms = [
        *static_arms(farm, [copy], TRAIN).values(),
        *(relearning_arm(farm, [copy], TRAIN, MONTHS, b) for b in (None, 1.0)),
    ]
    for arm in arms:
        np.testing.assert_allclose(arm.copies[0], arm.base[copy.start : copy.stop, 0], rtol=1e-9)


def test_sibling_median_needs_three_running() -> None:
    row = np.array([[[1.0], [2.0], [9.0], [np.nan]], [[1.0], [2.0], [np.nan], [np.nan]]])
    np.testing.assert_array_equal(sibling_median(row), [[2.0], [np.nan]])
    even = np.array([[[1.0], [2.0], [4.0], [9.0]]])
    assert sibling_median(even)[0, 0] == 3.0


def test_calibration_blocks_are_never_fitted_and_cover_the_year() -> None:
    fit, blocks = split_window(0, YEAR)
    assert not any(fit[b].any() for b in blocks)
    assert len(blocks) == 7
    assert {b.stop - b.start for b in blocks} == {8 * DAY}


def capped_counter(flags: BoolArray) -> list[bool]:
    count, on, out = 0, False, list[bool]()
    for flagged in flags.tolist():
        count = min(count + 1, 72) if flagged else max(count - 1, 0)
        on = count >= 72 or (on and count > 0)
        out.append(on)
    return out


def test_many_counters_match_a_single_capped_counter() -> None:
    rng = np.random.default_rng(1)
    flags: BoolArray = rng.random((3000, 4)) < np.array([0.3, 0.5, 0.6, 0.9])
    on = hot.counter_alarms(flags, np.ones_like(flags), np.zeros_like(flags))
    for i in range(4):
        np.testing.assert_array_equal(on[:, i], capped_counter(flags[:, i]))


def test_a_long_alarm_clears_half_a_day_after_the_cause_ends() -> None:
    flags = np.zeros((100 * DAY, 1), dtype=np.bool_)
    flags[: 90 * DAY] = True
    on = hot.counter_alarms(flags, np.ones_like(flags), np.zeros_like(flags))[:, 0]
    assert np.flatnonzero(on)[-1] == 90 * DAY + 70


def test_the_counter_holds_without_a_score_and_clears_after_a_day_stopped() -> None:
    rows = 80 + 2 * DAY
    ready = np.ones((rows, 1), dtype=np.bool_)
    ready[80 : 80 + DAY + 10] = False
    flags = np.zeros((rows, 1), dtype=np.bool_)
    flags[:80] = True
    on = hot.counter_alarms(flags, ready, hot.lasting(~ready, DAY))[:, 0]
    assert on[79 : 80 + DAY - 1].all()
    assert not on[80 + DAY - 1 :].any()


def test_stops_join_short_gaps_and_mark_the_time_around_them_unhealthy() -> None:
    down = np.zeros((200 * DAY, 1), dtype=np.bool_)
    a = 100 * DAY
    down[a : a + 100] = True
    down[a + 130 : a + 180] = True  # 5 h later: the same stop, 25 h down in all
    down[a + 30 * DAY : a + 30 * DAY + 100] = True  # 17 h: too short
    stops = hot.find_stops(down)
    assert stops == [Stop(0, a, a + 180)]
    healthy = hot.healthy_time(down.shape[0], 1, stops)[:, 0]
    np.testing.assert_array_equal(np.flatnonzero(~healthy), np.arange(a - 60 * DAY, a + 180 + 14 * DAY))


def test_only_stops_that_could_be_a_component_fault_are_kept() -> None:
    stops = [Stop(0, 1000, 1200), Stop(0, 3000, 3200), Stop(1, 5000, 5200), Stop(1, 7000, 7200)]

    def alarm(turbine: str, code: int, a: int, b: int) -> Alarm:
        return Alarm(turbine, code, hot.START + a * hot.STEP, hot.START + b * hot.STEP)

    log = [
        alarm("T01", 8210, 1000, 1190),  # icing, the longest alarm of the first stop
        alarm("T01", 777, 1000, 1010),
        alarm("T01", 777, 3000, 3150),  # a fault that outlasts the wind alarm
        alarm("T01", 8000, 3000, 3010),
        alarm("T01", 8210, 5000, 5200),  # another turbine's alarm
    ]
    farm = np.zeros((8000, 6), dtype=np.bool_)
    farm[6996:7010, :5] = True  # five turbines down in the hour the last stop begins
    assert hot.component_stops(stops, log, ["T01", "T02"], farm) == [stops[1], stops[2]]


def test_a_catch_needs_a_sign_the_untouched_turbine_did_not_give() -> None:
    rows = 400 * DAY
    copies = [Copy(0, 2, 5.0, 100 * DAY, 280 * DAY), Copy(1, 2, 5.0, 100 * DAY, 280 * DAY)]
    base = np.zeros((rows, 2))
    base[90 * DAY : 270 * DAY, 1] = 5.0  # turbine 1 is in alarm by itself
    loud = np.zeros(180 * DAY)
    loud[100 * DAY :] = 5.0
    reset = np.zeros((rows, 2), dtype=np.bool_)
    arm = ArmScores(base, [loud, loud], [], [[], []])
    first, second = hot.judge(arm, copies, reset, 1.0).caught_after_days
    assert first == pytest.approx(100.5, abs=0.1)
    assert second is None
    quiet = ArmScores(
        np.zeros((rows, 2)),
        [np.zeros(180 * DAY)] * 2,
        [],
        [[Notice(0, 130 * DAY, (2,))], [Notice(1, 130 * DAY, (0,))]],  # the second names another sensor
    )
    result = hot.judge(quiet, copies, reset, 1.0)
    assert result.caught_after_days == [30.0, None]
    assert result.caught_by_alarm == [False, False]
    same = ArmScores(quiet.base, quiet.copies, [Notice(0, 161 * DAY, (1,))], quiet.copy_notices)
    assert hot.judge(same, copies, reset, 1.0).caught_after_days == [None, None]  # a month out of step


def group_of(stops: list[Stop], turbines: int = 3, rows: int = 400 * DAY) -> hot.Group:
    values = np.zeros((rows, turbines, 1), dtype=np.float32)
    always = np.ones((rows, turbines), dtype=np.bool_)
    names = [f"T{i + 1:02d}" for i in range(turbines)]
    return hot.Group(
        farm=Farm(hot.START, names, ["x"], values, always, always),
        targets=["x"],
        inputs=Inputs(values, values, np.empty((turbines, 0), dtype=np.int64)),
        healthy=hot.healthy_time(rows, turbines, stops),
        reset=~always,
        stops=stops,
        nearest=np.array([[1, 2], [0, 2], [1, 0]]),
    )


def test_a_run_up_is_matched_to_the_nearest_turbine_that_was_healthy_throughout() -> None:
    a = 200 * DAY
    stops = [Stop(0, a, a + DAY), Stop(1, a + 20 * DAY, a + 22 * DAY)]
    pairs = hot.match_run_ups(stops, group_of(stops), 0)
    # Turbine 1 is about to stop itself, so turbine 0's twin is turbine 2.
    assert pairs[0] == hot.Pair(turbine=0, twin=2, start=a - 60 * DAY, stop=a)


def test_a_run_up_that_holds_an_earlier_stop_is_left_out() -> None:
    a = 200 * DAY
    stops = [Stop(0, a, a + DAY), Stop(0, a + 70 * DAY, a + 72 * DAY), Stop(0, a + 170 * DAY, a + 172 * DAY)]
    assert [p.stop for p in hot.match_run_ups(stops, group_of(stops), 0)] == [a, a + 170 * DAY]


def test_the_worst_turbine_cannot_set_the_line() -> None:
    counted = np.array([100, 100, 200])
    assert hot.without_worst(np.array([90, 1, 2]), counted) == pytest.approx(0.01)


def test_the_bootstrap_interval_covers_turbines_and_quarters() -> None:
    boot = hot.Bootstrap(4, 6)
    same = np.full((4, 6), 0.3)
    value, (low, high) = boot.interval(lambda w: hot.ratio(same, np.ones((4, 6)), w))
    assert (value, low, high) == pytest.approx((0.3, 0.3, 0.3))
    one_turbine = np.zeros((4, 6))
    one_turbine[0] = 1.0
    value, (low, high) = boot.interval(lambda w: hot.ratio(one_turbine, np.ones((4, 6)), w))
    assert value == 0.25
    assert low == 0.0
    assert high >= 0.5


def test_the_line_needs_room_on_both_sides() -> None:
    assert hot.choose_line([0.2, 0.009, 0.02, 0.01, 0.005, 0.0]) == (4, True)
    assert hot.choose_line([0.2, 0.2]) == (1, False)


def test_months_and_ratio() -> None:
    first = datetime(2017, 11, 1, tzinfo=UTC)
    rows = hot.month_starts(first, datetime(2018, 2, 1, tzinfo=UTC))
    assert np.diff(rows).tolist() == [30 * DAY, 31 * DAY, 31 * DAY]
    ones = np.ones((2, 2))
    assert hot.ratio(ones, 2 * ones, ones) == 0.5
    assert np.isnan(hot.ratio(ones, 0 * ones, ones))


class StopRunError(Exception):
    """Raised in place of reading any turbine data."""


@dataclass
class Exam:
    """An exam plan in its own git repository, stopped where it would read turbines."""

    plan: hot.HotPlan
    runs: Path
    read: list[list[str]]  # the turbine groups it asked for

    def run(self, *, rehearse: bool = False) -> None:
        hot.run_hot_exam(self.plan, self.runs / str(len(self.read)), rehearse)

    @property
    def lock(self) -> Path:
        return self.plan.results_dir / "x.lock"


def _git(folder: Path, *args: str) -> None:
    who = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", *who, *args], cwd=folder, check=True, capture_output=True)


@pytest.fixture
def exam(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Exam:
    frozen = tmp_path / "frozen.json"
    lines = hot.HotFrozen(
        source_run_id="r", git_sha="s", k={}, budget=1, k_met={}, alarm_share={}, notices_per_turbine_year={}
    )
    frozen.write_text(lines.model_dump_json())
    _git(tmp_path, "init")
    _git(tmp_path, "add", "frozen.json")
    _git(tmp_path, "commit", "-m", "freeze")
    monkeypatch.setattr(pipeline, "git_state", lambda: {"git_sha": "s", "git_dirty": False})
    plan = hot.HotPlan(
        name="x",
        raw=tmp_path,
        processed=tmp_path,
        detector=tmp_path,
        development=["T01"],
        heldout=["T02"],
        frozen=frozen,
        results_dir=tmp_path,
    )
    made = Exam(plan, tmp_path / "runs", [])

    def read_group(_plan: hot.HotPlan, names: list[str], _to: datetime) -> None:
        made.read.append(names)
        raise StopRunError

    monkeypatch.setattr(hot, "read_group", read_group)
    return made


def test_the_exam_runs_once(exam: Exam) -> None:
    with pytest.raises(StopRunError):
        exam.run()  # the lock is already written when the first turbine is read
    with pytest.raises(RuntimeError, match="spent"):
        exam.run()
    assert exam.read == [["T02"]]


def test_a_rehearsal_reads_development_turbines_and_leaves_no_lock(exam: Exam) -> None:
    with pytest.raises(StopRunError):
        exam.run(rehearse=True)
    assert exam.read == [["T01"]]
    assert not exam.lock.exists()


@pytest.mark.parametrize("dirty", [True, None])  # None: git could not be read
def test_the_exam_refuses_a_dirty_or_unknown_tree(
    exam: Exam, monkeypatch: pytest.MonkeyPatch, dirty: bool | None
) -> None:
    monkeypatch.setattr(pipeline, "git_state", lambda: {"git_sha": "s", "git_dirty": dirty})
    with pytest.raises(RuntimeError, match="commit first"):
        exam.run()
    assert not exam.read
    assert not exam.lock.exists()


def test_the_exam_refuses_a_frozen_file_that_is_not_committed(exam: Exam) -> None:
    _git(exam.plan.results_dir, "rm", "--cached", "frozen.json")
    with pytest.raises(RuntimeError, match=r"commit frozen\.json first"):
        exam.run()
    assert not exam.read


@pytest.mark.parametrize("command", ["exam", "checks-exam", "hot-exam"])
def test_every_exam_command_refuses_a_plan_that_is_not_committed(
    exam: Exam, monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    folder = exam.plan.results_dir
    (folder / "plan.yaml").write_text("name: x\n")
    monkeypatch.chdir(folder)  # `just` passes the plan relative to the working directory
    result = CliRunner().invoke(app, [command, "plan.yaml"])
    assert str(result.exception) == "commit plan.yaml first"
    _git(folder, "add", "plan.yaml")
    _git(folder, "commit", "-m", "plan")
    # Committed, it gets as far as being read, and this one is not a whole plan.
    assert isinstance(CliRunner().invoke(app, [command, "plan.yaml"]).exception, ValidationError)


def stamp_text(when: datetime) -> str:
    """As published: some files drop the time at midnight."""
    return f"{when:%Y-%m-%d}" if when.hour == when.minute == 0 else f"{when}.000"


def _raw_year(raw: Path) -> None:
    described = [
        ("Power", "wtc_ActPower_mean", "tblSCTurGrid"),
        ("Oil", "wtc_GeOilTmp_mean", "tblSCTurTemp"),
        ("Hub", "wtc_HubTemp_mean", "tblSCTurTemp"),
        ("Generator", "wtc_GenRpm_mean", "tblSCTurbine"),
        ("Pitch", "wtc_PitcPosA_mean", "tblSCTurbine"),
        ("Pressure", "wtc_GearPres_mean", "tblSCTurPress"),
        ("Wind", "wtc_AcWindSp_mean", "tblSCTurbine"),
        ("Running", RUNNING, "tblSCTurFlag"),
        ("Ready", "wtc_ScReToOp_timeon", "tblSCTurFlag"),
        ("Not wanted", "wtc_ScTurSto_timeon", "tblSCTurFlag"),
    ]
    pl.DataFrame(
        described, schema=["Field Description", "Manufacturer Name", "Table"], orient="row"
    ).write_csv(raw / "Hill_of_Towie_turbine_fields_description.csv")
    with zipfile.ZipFile(raw / "2016.zip", "w") as archive:
        for month in range(1, 13):
            begin = datetime(2016, month, 1)
            for table in TABLES:
                columns = [c for _, c, t in described if t == table]
                lines = [",".join(["TimeStamp", "StationId", *columns])]
                for k in (0, 1, 2):  # end of period: the last row of the month before, then rows 0 and 1
                    stamp = begin + timedelta(minutes=10 * k)
                    for station in (2304510, 2304512):
                        value = 999 if table == "tblSCTurTemp" and k == 2 else station - 2304500 + k
                        value = 600 if table == "tblSCTurFlag" else value
                        lines.append(
                            ",".join([stamp_text(stamp), str(station), *[str(value)] * len(columns)])
                        )
                archive.writestr(f"{table}_2016_{month:02d}.csv", "\n".join(lines) + "\n")
            archive.writestr(
                f"tblAlarmLog_2016_{month:02d}.csv",
                "TimeOn,TimeOff,StationNr,Alarmcode\n"
                f"{stamp_text(begin)},{begin + timedelta(hours=1)}.000,2304512,8210\n"
                f"{begin}.000,,2304512,1\n",
            )
    with zipfile.ZipFile(raw / "Hill_of_Towie_ShutdownDuration.zip", "w") as archive:
        archive.writestr(
            "ShutdownDuration.csv",
            "TimeStamp_StartFormat,TurbineName,ShutdownDuration\r\n"
            "2016-01-01 00:10:00+00:00,T03,600\r\n2016-01-01 00:20:00+00:00,T03,0\r\n"
            "2016-01-01 00:10:00+00:00,T02,600\r\n",
        )


def test_reading_the_published_files(tmp_path: Path) -> None:
    raw, processed = tmp_path / "raw", tmp_path / "processed"
    raw.mkdir()
    _raw_year(raw)
    ingest(raw, processed, range(2016, 2017))
    tags = [c for columns in fields(raw).values() for c in columns if c.endswith("_mean")]
    start = datetime(2016, 1, 1, tzinfo=UTC)
    farm = load(processed, tags, limits(raw), ["T03", "T01"], start, datetime(2016, 2, 2, tzinfo=UTC))
    power = farm.column("wtc_ActPower_mean")
    assert power[:2].tolist() == [[13.0, 11.0], [14.0, 12.0]]  # the period that ends 00:10 is row 0
    assert farm.running[:3].tolist() == [[True, True], [True, True], [False, False]]
    oil = farm.column("wtc_GeOilTmp_mean")
    assert oil[0].tolist() == [13.0, 11.0]
    assert np.isnan(oil[1]).all()  # 999 degrees is a failed sensor
    assert np.isnan(farm.column("wtc_HubTemp_mean")[1]).all()
    assert power[31 * DAY - 1].tolist() == [12.0, 10.0]
    assert power[31 * DAY].tolist() == [13.0, 11.0]
    down = downtime(raw, ["T01", "T03"], start, datetime(2016, 1, 2, tzinfo=UTC))
    assert np.argwhere(down).tolist() == [[1, 1]]
    log = alarm_log(processed, ["T03"], range(2016, 2017))
    assert len(log) == 12
    assert log[0] == Alarm("T03", 8210, start, start + timedelta(hours=1))
