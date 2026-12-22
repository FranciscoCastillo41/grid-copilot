"""Read Hill of Towie (21 real wind turbines, 10-minute rows) from its published zips (ADR 0027).

`ingest` copies the needed columns into one parquet file per year. `load` returns only the turbines and dates
it is asked for, so tuning never touches a held-out turbine.
"""

from __future__ import annotations

import io
import logging
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import numpy.typing as npt
import polars as pl

log = logging.getLogger(__name__)

FloatArray = npt.NDArray[np.float64]
Float32Array = npt.NDArray[np.float32]
BoolArray = npt.NDArray[np.bool_]
IntArray = npt.NDArray[np.int64]

STEP = timedelta(minutes=10)
FULL_PERIOD = 600.0  # seconds
FIRST_STATION = 2304510  # T01
AMBIENT = "wtc_AmbieTmp_mean"
RUNNING, READY = "wtc_ScInOper_timeon", "wtc_ScReToOp_timeon"
OPERATING = ["wtc_AcWindSp_mean", "wtc_ActPower_mean", "wtc_GenRpm_mean", "wtc_PitcPosA_mean", AMBIENT]
ANGLES = {"wtc_NacelPos_mean"}
# Described by the publisher but missing from some or all of the 2016 to 2022 files.
ABSENT = {
    "wtc_ActualWindDirection_mean",
    "wtc_Gen2U1Tm_mean",
    "wtc_Gen2V1Tm_mean",
    "wtc_Gen2W1Tm_mean",
    "wtc_GenBeITm_mean",
    "wtc_GenBeOTm_mean",
    "wtc_GenCoTmA_mean",
    "wtc_GenCoTmB_mean",
    "wtc_TraRoomT_mean",
    "wtc_TrafL1Tm_mean",
    "wtc_TrafL2Tm_mean",
    "wtc_TrafL3Tm_mean",
    "wtc_TrafOilT_mean",
    "wtc_YawPress_mean",
}
TABLES = ["tblSCTurGrid", "tblSCTurPress", "tblSCTurbine", "tblSCTurTemp", "tblSCTurFlag"]
FIELDS_FILE = "Hill_of_Towie_turbine_fields_description.csv"
SHUTDOWN_FILE = "Hill_of_Towie_ShutdownDuration.zip"
# Anything outside is a failed sensor, not a reading. Operating signals too: models learn from them.
TEMPERATURE_LIMITS = (-40.0, 250.0)
OPERATING_LIMITS = {
    "wtc_AcWindSp_mean": (0.0, 60.0),
    "wtc_ActPower_mean": (-500.0, 3500.0),
    "wtc_GenRpm_mean": (-50.0, 2500.0),
    "wtc_PitcPosA_mean": (-20.0, 100.0),
}


@dataclass(frozen=True)
class Farm:
    """Some turbines on one gap-free 10-minute clock. Arrays are [time, turbine, ...]."""

    start: datetime  # start of the first period, UTC
    turbines: list[str]
    tags: list[str]
    values: Float32Array  # every `_mean` field; NaN where absent
    running: BoolArray  # generating for the full 10 minutes
    ready: BoolArray  # running, or able to run for the full 10 minutes; False where there is no row

    def row(self, when: datetime) -> int:
        return (when - self.start) // STEP

    def column(self, tag: str) -> Float32Array:
        return self.values[:, :, self.tags.index(tag)]


@dataclass(frozen=True)
class Alarm:
    turbine: str
    code: int
    start: datetime
    end: datetime


def station(turbine: str) -> int:
    return FIRST_STATION + int(turbine[1:]) - 1


def fields(raw: Path) -> dict[str, list[str]]:
    """Table to columns: every `_mean` field described and present, and the two time counters."""
    described = pl.read_csv(raw / FIELDS_FILE, encoding="utf8-lossy")
    out: dict[str, list[str]] = {}
    for name, table in described.select("Manufacturer Name", "Table").iter_rows():
        if table in TABLES and name not in ABSENT and (name.endswith("_mean") or name in (RUNNING, READY)):
            out.setdefault(table, []).append(name)
    return out


def temperature_tags(raw: Path) -> list[str]:
    return [c for c in fields(raw)["tblSCTurTemp"] if c != AMBIENT]


def limits(raw: Path) -> dict[str, tuple[float, float]]:
    return dict.fromkeys(fields(raw)["tblSCTurTemp"], TEMPERATURE_LIMITS) | OPERATING_LIMITS


def _utc(column: str, strict: bool = True) -> pl.Expr:
    """Timestamps as UTC, with or without an offset or fractions of a second. Midnight may be a bare date."""
    text = pl.col(column).str.slice(0, 19).str.replace("T", " ")
    full = pl.when(text.str.len_chars() == 10).then(text + " 00:00:00").otherwise(text)
    return full.str.to_datetime("%Y-%m-%d %H:%M:%S", strict=strict)


def _table(archive: zipfile.ZipFile, name: str, columns: list[str]) -> pl.DataFrame:
    raw = archive.read(name)
    header = raw[: raw.index(b"\n")].decode("utf-8-sig").strip().split(",")
    key = "StationId" if "StationId" in header else "StationNr"
    missing = [c for c in columns if c not in header]
    if missing:
        raise ValueError(f"{name}: no columns {missing}")
    frame = pl.read_csv(
        io.BytesIO(raw), columns=["TimeStamp", key, *columns], infer_schema=False, encoding="utf8-lossy"
    )
    return frame.select(
        (_utc("TimeStamp") - STEP).alias("start"),  # published as end of period
        pl.col(key).cast(pl.Int64).alias("station"),
        *(pl.col(c).cast(pl.Float32, strict=False) for c in columns),
    ).unique(["start", "station"], keep="last", maintain_order=True)


def _member(archive: zipfile.ZipFile, name: str) -> str:
    found = [n for n in archive.namelist() if n.rsplit("/", 1)[-1] == name]
    if len(found) != 1:
        raise ValueError(f"expected one {name} in the archive, found {found}")
    return found[0]


def ingest(raw: Path, processed: Path, years: range) -> None:
    """One parquet of readings and one of alarms per year. Prints row counts only, never values."""
    processed.mkdir(parents=True, exist_ok=True)
    wanted = fields(raw)
    for year in years:
        out = processed / f"{year}.parquet"
        if out.exists():
            continue
        months: list[pl.DataFrame] = []
        alarms: list[pl.DataFrame] = []
        with zipfile.ZipFile(raw / f"{year}.zip") as archive:
            for month in range(1, 13):
                stem = f"{year}_{month:02d}.csv"
                parts = [_table(archive, _member(archive, f"{t}_{stem}"), c) for t, c in wanted.items()]
                joined = parts[0]
                for part in parts[1:]:
                    joined = joined.join(part, on=["start", "station"], how="full", coalesce=True)
                months.append(joined)
                log_file = pl.read_csv(
                    archive.read(_member(archive, f"tblAlarmLog_{stem}")),
                    columns=["TimeOn", "TimeOff", "StationNr", "Alarmcode"],
                    infer_schema=False,
                    encoding="utf8-lossy",
                )
                alarms.append(
                    log_file.select(
                        _utc("TimeOn", strict=False).alias("on"),
                        _utc("TimeOff", strict=False).alias("off"),
                        pl.col("StationNr").cast(pl.Int64, strict=False).alias("station"),
                        pl.col("Alarmcode").cast(pl.Int64, strict=False).alias("code"),
                    )
                )
        ended = pl.concat(alarms)
        usable = ended.drop_nulls()
        log.info("%d: %d of %d alarms have both times and a code", year, usable.height, ended.height)
        usable.write_parquet(processed / f"{year}-alarms.parquet")
        frame = pl.concat(months).unique(["start", "station"], keep="last").sort("start", "station")
        frame.write_parquet(out)
        log.info("%d: %d rows from %d stations", year, frame.height, frame["station"].n_unique())


def load(
    processed: Path,
    tags: list[str],
    valid: dict[str, tuple[float, float]],
    turbines: list[str],
    start: datetime,
    end: datetime,
) -> Farm:
    """`valid`: the lowest and highest believable reading per tag. Readings outside become NaN."""
    rows = (end - start) // STEP
    columns = [*tags, RUNNING, READY]
    cube = np.full((rows, len(turbines), len(columns)), np.nan, dtype=np.float32)
    naive = start.replace(tzinfo=None)
    for year in range(start.year, (end - STEP).year + 1):
        frame = (
            pl.scan_parquet(processed / f"{year}.parquet")
            .filter(
                pl.col("station").is_in([station(t) for t in turbines]),
                pl.col("start") >= naive,
                pl.col("start") < end.replace(tzinfo=None),
            )
            .select("start", "station", *columns)
            .collect()
        )
        offset = (frame["start"] - naive).dt.total_seconds().to_numpy()
        on_clock = offset % STEP.total_seconds() == 0
        at = (offset // STEP.total_seconds()).astype(np.int64)
        lane = np.array([station(t) for t in turbines])
        which = np.argmax(frame["station"].to_numpy()[:, None] == lane[None, :], axis=1)
        cube[at[on_clock], which[on_clock]] = frame.select(columns).to_numpy()[on_clock]
        if not on_clock.all():
            log.warning("%d: %d rows off the 10-minute clock left out", year, int((~on_clock).sum()))
    values = cube[:, :, :-2]
    for tag, (low, high) in valid.items():
        column = values[:, :, tags.index(tag)]
        column[(column < low) | (column > high)] = np.nan
    running = cube[:, :, -2] >= FULL_PERIOD
    ready = cube[:, :, -1] >= FULL_PERIOD
    log.info(
        "%.2f%% of running rows are not marked ready", 100 * float((running & ~ready).sum() / running.sum())
    )
    return Farm(
        start=start,
        turbines=turbines,
        tags=tags,
        values=values,
        running=running,
        ready=ready | running,
    )


def downtime(raw: Path, turbines: list[str], start: datetime, end: datetime) -> BoolArray:
    """[time, turbine]: the publisher counts any shutdown time in this period."""
    with zipfile.ZipFile(raw / SHUTDOWN_FILE) as archive:
        frame = pl.read_csv(
            archive.read(_member(archive, "ShutdownDuration.csv")),
            schema_overrides={"ShutdownDuration": pl.Float64},
        ).filter(pl.col("TurbineName").is_in(turbines), pl.col("ShutdownDuration") > 0)
    offset = frame.select(_utc("TimeStamp_StartFormat") - start.replace(tzinfo=None)).to_series()
    at = (offset.dt.total_seconds() // STEP.total_seconds()).to_numpy().astype(np.int64)
    which = np.array([turbines.index(t) for t in frame["TurbineName"]], dtype=np.int64)
    rows = (end - start) // STEP
    inside = (at >= 0) & (at < rows)
    down = np.zeros((rows, len(turbines)), dtype=np.bool_)
    down[at[inside], which[inside]] = True
    return down


def alarm_log(processed: Path, turbines: list[str], years: range) -> list[Alarm]:
    """Alarms with a start, an end and a code. One with no end says nothing about its length."""
    names = {station(t): t for t in turbines}
    out: list[Alarm] = []
    for year in years:
        frame = pl.read_parquet(processed / f"{year}-alarms.parquet").filter(
            pl.col("station").is_in(list(names))
        )
        for on, off, number, code in frame.select("on", "off", "station", "code").iter_rows():
            out.append(Alarm(names[number], code, on.replace(tzinfo=UTC), off.replace(tzinfo=UTC)))
    return out
