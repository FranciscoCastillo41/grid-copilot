# Ingest benchmarks

How to reproduce: `just fetch-hai && just bench-compare` (runs `ingest/bench/compare.py`), and
`cd ingest && cargo bench -p hai-ingest` for the per-stage criterion benches.
Each implementation does the same work on one file: read the gzip CSV, parse KST times to UTC,
drop duplicate/out-of-order rows, count gaps, null NaN/inf, split labels into their own file,
write ZSTD Parquet. Every run is a fresh process; peak RSS comes from `wait4`.

Machine for all numbers below: cloud dev container, Intel Xeon @ 2.30 GHz, 4 logical CPUs,
Linux 6.18 x86_64, Rust 1.97.0 release build, Python 3.13 with polars 1.x and pandas 2.x.
"Before" is `main` at `bf87186`, rebuilt and re-run on the same machine in the same session.

## End to end, train3 (478,801 rows × 84 columns, 64.8 MiB gzip, 250 MiB CSV), median of 5

| Implementation | Median wall (s) | p90 wall (s) | Rows/s | Peak RSS (MiB) |
|---|---:|---:|---:|---:|
| Rust before (`bf87186`, 1 thread) | 2.79 | 2.88 | 171,357 | 152 |
| **Rust now (4 threads)** | **1.28** | 1.32 | **373,193** | 291 |
| Python polars (4 threads) | 1.74 | 1.77 | 274,854 | 1,436 |
| Python polars (`POLARS_MAX_THREADS=1`, median of 3) | 3.96 | | 121,051 | |
| Python pandas | 15.89 | 16.93 | 30,132 | 2,158 |

Whole HAI 21.03 (8 files, 1,323,608 rows) with `hai-cli ingest`: **9.22 s → 4.35 s**.
All 24 Parquet and manifest files are byte-identical before and after; `validation.md` differs
only in one reworded pointer line.

## Per stage (criterion, 600-row fixture, compared with `main` as a saved baseline)

| Stage | Before | Now | Change |
|---|---:|---:|---:|
| read (CSV → Arrow, 1 thread) | 1.653 ms | 1.324 ms | −19.9% |
| validate | 15.0 µs | 14.7 µs | −2.2% |
| end to end incl. gzip, Parquet, hashing | 7.19 ms | 7.58 ms | **+5.3% (flagged)** |

The end-to-end bench runs a 600-row file, which takes the single-threaded path, so it measures
fixed costs. Two runs of the same `main` build gave 6.73 ms and 7.19 ms, so this +5.3% is close to
noise on this machine, but it is just over the 5% flag in `/bench`, so it is reported as a
regression rather than waved away. On real files the CLI is faster at every size we tried, including the
600-row fixture (13.0 ms → 12.3 ms per process, median of 60).

## What changed and why it helped

| Change | Effect on train3 |
|---|---|
| Clinger fast path for decimals (`number.rs`), with fallback to `str::parse` | read stage 1.31 s → 0.98 s on one core |
| Parse chunks on N threads while one thread decompresses (`parallel.rs`) | parse cost spread over 3–4 cores |
| Encode Parquet columns of each row group in parallel (`write.rs`) | write 0.73 s → ~0.31 s |

## Against the standard

- **Per-core target (≥ 1M rows/s) not met.** The parse stage does ~450k rows/s per core
  (600 rows in 1.32 ms). End to end, gzip decompression on one thread (~0.7 s of the 1.28 s)
  is now the floor; see roadmap item 3 in `README.md`.
- **Memory:** 291 MiB peak, up from 152 MiB, because chunks (capped at 4 per thread) and a full
  row group are in flight at once. That is 1.2× the 250 MiB uncompressed input (budget 2×), and
  4.9× less than polars.
