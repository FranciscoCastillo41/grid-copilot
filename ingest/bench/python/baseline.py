# /// script
# requires-python = ">=3.12"
# dependencies = ["polars==1.*", "pandas==2.*", "pyarrow>=17"]
# ///
"""Python baselines for the Rust ingest step.

Does the same work as `hai-cli ingest` for one file, so the timings compare
like with like: read CSV (.gz ok), parse local time as KST and convert to UTC,
drop duplicate and out-of-order timestamps, count gaps > 1 s, null out NaN/inf,
split label columns into their own file, write ZSTD Parquet.

Each library parses numbers straight to their type in its own CSV reader, the fastest way it offers, rather than
reading strings and casting them.

Usage: uv run ingest/bench/python/baseline.py {polars|pandas} <input.csv[.gz]> <out_dir>
"""

from __future__ import annotations

import csv
import gzip
import sys
from pathlib import Path

KST_OFFSET_HOURS = 9


def read_header(src: Path) -> tuple[str, list[str], list[str]]:
    """The time column, the tag columns and the label columns."""
    with gzip.open(src, "rt") if src.suffix == ".gz" else src.open() as f:
        columns = next(csv.reader(f))
    time_col = "time" if "time" in columns else "timestamp"
    labels = [c for c in columns if c.lower().startswith("attack")]
    return time_col, [c for c in columns if c != time_col and c not in labels], labels


def run_polars(src: Path, out: Path) -> int:
    import polars as pl

    time_col, tags, labels = read_header(src)
    types = {time_col: pl.String} | dict.fromkeys(tags, pl.Float64) | dict.fromkeys(labels, pl.Int8)
    df = pl.read_csv(src, schema_overrides=types, ignore_errors=True)  # a bad cell becomes null
    df = df.select(
        (
            pl.col(time_col).str.to_datetime("%Y-%m-%d %H:%M:%S", time_unit="ms", strict=False)
            - pl.duration(hours=KST_OFFSET_HOURS)
        )
        .dt.replace_time_zone("UTC")
        .alias("timestamp"),
        *[pl.when(pl.col(c).is_finite()).then(pl.col(c)).alias(c) for c in tags],
        *labels,
    )
    df = df.filter(pl.col("timestamp").is_not_null())
    # Keep a row only if it is strictly later than every row before it.
    df = df.filter(
        pl.col("timestamp") > pl.col("timestamp").cum_max().shift(1).fill_null(pl.datetime(1, 1, 1, time_zone="UTC"))
    )
    gaps = df.select((pl.col("timestamp").diff().dt.total_milliseconds() > 1000).sum()).item()
    out.mkdir(parents=True, exist_ok=True)
    df.select("timestamp", *tags).write_parquet(out / "features.parquet", compression="zstd", compression_level=3)
    if labels:
        df.select("timestamp", *labels).write_parquet(out / "labels.parquet", compression="zstd", compression_level=3)
    print(f"polars rows={df.height} gaps={gaps}", file=sys.stderr)
    return df.height


def run_pandas(src: Path, out: Path) -> int:
    import numpy as np
    import pandas as pd

    time_col, tags, labels = read_header(src)
    # pyarrow is pandas' only multi-threaded CSV engine. A column with a bad cell arrives as strings, and
    # `to_numeric` below nulls the cell; on a numeric column it is a no-op.
    df = pd.read_csv(src, engine="pyarrow")
    ts = pd.to_datetime(df[time_col], format="%Y-%m-%d %H:%M:%S", errors="coerce")
    ts = ts.dt.tz_localize(f"Etc/GMT-{KST_OFFSET_HOURS}").dt.tz_convert("UTC").astype("datetime64[ms, UTC]")
    feats = df[tags].apply(pd.to_numeric, errors="coerce").replace([np.inf, -np.inf], np.nan)
    frame = pd.concat(
        [ts.rename("timestamp"), feats, df[labels].apply(pd.to_numeric, errors="coerce").astype("Int8")], axis=1
    )
    frame = frame[frame["timestamp"].notna()]
    prev_max = frame["timestamp"].cummax().shift(1)
    frame = frame[prev_max.isna() | (frame["timestamp"] > prev_max)]
    gaps = int((frame["timestamp"].diff().dt.total_seconds() > 1).sum())
    out.mkdir(parents=True, exist_ok=True)
    frame[["timestamp", *tags]].to_parquet(out / "features.parquet", compression="zstd", index=False)
    if labels:
        frame[["timestamp", *labels]].to_parquet(out / "labels.parquet", compression="zstd", index=False)
    print(f"pandas rows={len(frame)} gaps={gaps}", file=sys.stderr)
    return len(frame)


def main() -> None:
    if len(sys.argv) != 4 or sys.argv[1] not in {"polars", "pandas"}:
        sys.exit(__doc__)
    engine, src, out = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
    (run_polars if engine == "polars" else run_pandas)(src, out)


if __name__ == "__main__":
    main()
