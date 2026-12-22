"""Read CARE to Compare (real wind turbines, 10-minute rows) straight from its published zip (ADR 0026).

Labels live in one `event_info.csv` per farm and are read only by `read_events`; turbine files carry none.
"""

from __future__ import annotations

import io
import logging
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import numpy.typing as npt
import polars as pl

log = logging.getLogger(__name__)

FloatArray = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]
IntArray = npt.NDArray[np.int64]

ROWS_PER_DAY = 144
NORMAL_STATUS = (0, 2)  # the paper's Table 3.3: normal operation, idling
MAX_MISSING = 0.01


@dataclass(frozen=True)
class Machine:
    """One dataset: a turbine's usable rows in order, split into training and prediction."""

    farm: str
    event_id: int
    asset: int
    tags: list[str]
    train: FloatArray
    prediction: FloatArray
    row_id: IntArray  # of the prediction rows
    hours: FloatArray  # time of the prediction rows
    incomplete: int  # prediction rows left out because a sensor had no value


@dataclass(frozen=True)
class Event:
    """The labelled window of one dataset, as inclusive row ids. A fault starts where the window ends."""

    fault: bool
    first_id: int
    last_id: int
    end_hours: float


def _member(archive: zipfile.ZipFile, farm: str, name: str) -> str:
    """The archive path of one of a farm's files, whatever folder the zip wraps everything in."""
    suffix = f"Wind Farm {farm}/{name}"
    found = [n for n in archive.namelist() if n == suffix or n.endswith(f"/{suffix}")]
    if len(found) != 1:
        raise ValueError(f"expected one {suffix} in the archive, found {found}")
    return found[0]


def _csv(archive: zipfile.ZipFile, farm: str, name: str) -> pl.DataFrame:
    return pl.read_csv(archive.read(_member(archive, farm, name)), separator=";", infer_schema_length=None)


def dataset_ids(path: Path, farm: str) -> list[int]:
    pattern = re.compile(rf"(?:^|/)Wind Farm {farm}/datasets/(\d+)\.csv$")
    with zipfile.ZipFile(path) as archive:
        ids = sorted(int(m.group(1)) for n in archive.namelist() if (m := pattern.search(n)))
    if not ids:
        raise ValueError(f"no datasets for wind farm {farm}")
    return ids


def _hours(column: str) -> pl.Expr:
    return pl.col(column).str.to_datetime("%Y-%m-%d %H:%M:%S").dt.epoch("s") / 3600


def read_events(path: Path, farm: str) -> dict[int, Event]:
    """The labels of a farm. For scoring only: a held-out farm's are read once, after freezing."""
    columns = ["event_id", "event_label", "event_start_id", "event_end_id", "event_end"]
    with zipfile.ZipFile(path) as archive:
        # Only what is scored, as text first: a bad byte in a free-text column must not stop the run.
        text = archive.read(_member(archive, farm, "event_info.csv")).decode("utf-8", errors="replace")
    frame = pl.read_csv(io.StringIO(text), separator=";", columns=columns, infer_schema=False).with_columns(
        _hours("event_end").alias("end_hours")
    )
    if frame.null_count().pipe(lambda n: sum(n.row(0))):
        raise ValueError(f"wind farm {farm}: empty cells in event_info.csv")
    unknown = set(frame["event_label"].unique()) - {"anomaly", "normal"}
    if unknown:
        raise ValueError(f"wind farm {farm}: unknown event labels {unknown}")
    return {
        int(r["event_id"]): Event(
            r["event_label"] == "anomaly", int(r["event_start_id"]), int(r["event_end_id"]), r["end_hours"]
        )
        for r in frame.iter_rows(named=True)
    }


def _truthy(value: object) -> bool:
    return str(value).strip().lower() == "true"


def _features(described: pl.DataFrame, columns: list[str]) -> tuple[list[str], set[str]]:
    """The average column of every sensor that is not a counter, and which of them are angles."""
    keep: list[str] = []
    angles: set[str] = set()
    for row in described.iter_rows(named=True):
        name = str(row["sensor_name"])
        column = next((c for c in (f"{name}_avg", name) if c in columns), None)
        if column is None or _truthy(row["is_counter"]):
            continue
        keep.append(column)
        if _truthy(row["is_angle"]):
            angles.add(column)
    if not keep:
        raise ValueError("no average column matches feature_description.csv")
    return keep, angles


def load_machine(path: Path, farm: str, event_id: int, *, live_status: bool = True) -> Machine:
    """`live_status=False`: the farm's status column was written from its fault log, so in the prediction rows
    it gives the answer away. It then cleans the training rows only, and every prediction row is kept.
    """
    with zipfile.ZipFile(path) as archive:
        described = _csv(archive, farm, "feature_description.csv")
        raw = archive.read(_member(archive, farm, f"datasets/{event_id}.csv"))
    header = raw[: raw.index(b"\n")].decode().strip().split(";")
    keep, angles = _features(described, header)
    frame = (
        pl.read_csv(
            io.BytesIO(raw),
            separator=";",
            columns=["id", "time_stamp", "asset_id", "train_test", "status_type_id", *keep],
            schema_overrides=dict.fromkeys(keep, pl.Float64),
        )
        .sort("id")
        .with_columns(_hours("time_stamp").alias("hours"))
    )
    normal = pl.col("status_type_id").is_in(NORMAL_STATUS)
    frame = frame.filter(normal if live_status else normal | (pl.col("train_test") != "train"))
    is_train = (frame["train_test"] == "train").to_numpy()
    values: list[FloatArray] = []
    tags: list[str] = []
    for column in keep:
        x = frame[column].to_numpy().astype(np.float64)
        if np.mean(~np.isfinite(x[is_train])) > MAX_MISSING:
            continue
        # Degrees: 359 and 1 are neighbours on a circle, not opposite ends of a scale.
        parts = {f"{column}_sin": np.sin(np.radians(x)), f"{column}_cos": np.cos(np.radians(x))}
        for tag, part in parts.items() if column in angles else [(column, x)]:
            tags.append(tag)
            values.append(part)
    matrix = np.column_stack(values)
    complete: BoolArray = np.isfinite(matrix).all(axis=1)
    train, prediction = is_train & complete, ~is_train & complete
    log.info(
        "farm %s dataset %d: %d tags, %d training rows, %d prediction rows, %d rows dropped as incomplete",
        *(farm, event_id, len(tags), train.sum(), prediction.sum(), (~complete).sum()),
    )
    return Machine(
        farm=farm,
        event_id=event_id,
        asset=int(frame["asset_id"][0]),
        tags=tags,
        train=matrix[train],
        prediction=matrix[prediction],
        row_id=frame["id"].to_numpy()[prediction].astype(np.int64),
        hours=frame["hours"].to_numpy()[prediction].astype(np.float64),
        incomplete=int((~is_train & ~complete).sum()),
    )
