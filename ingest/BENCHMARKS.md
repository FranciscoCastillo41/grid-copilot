# Ingest benchmarks

How to reproduce: `just fetch-hai && just bench-compare` (runs `ingest/bench/compare.py`), and
`cd ingest && cargo bench -p hai-ingest` for the per-stage criterion benches.
Each implementation does the same work on one file: read the gzip CSV, parse KST times to UTC,
drop duplicate/out-of-order rows, count gaps, null NaN/inf, split labels into their own file,
write ZSTD Parquet. Every run is a fresh process; peak RSS comes from `wait4`.

## Against Python, train3 (478,801 rows × 84 columns, 64.8 MiB gzip, 250 MiB CSV)

**On speed, Rust and polars tie on 4 CPUs. Rust uses about 2.2× less memory than polars and is about 2× faster than
pandas.** Three runs of `just bench-compare` on 2026-12-22, implementations taking turns, median of 5 in each:

| Implementation | Median wall (s), runs 1 / 2 / 3 | Slowest of all 15 (s) | Rows/s (median of the medians) | Peak RSS (MiB) |
|---|---:|---:|---:|---:|
| Rust (4 threads) | 3.55 / 3.72 / 4.10 | 4.47 | 128,719 | 359 |
| Python polars (4 threads) | 3.06 / 4.15 / 3.32 | 4.69 | 144,414 | 740 |
| Python pandas (`pyarrow` CSV engine) | 6.43 / 7.50 / 7.30 | 8.87 | 65,558 | 2,309 |

Machine: cloud VM, Intel Xeon @ 2.80 GHz, 4 logical CPUs, 15 GiB, Linux 6.18 x86_64, Rust 1.97.0 release build,
Python 3.12.3, polars 1.44.2, pandas 2.3.3, pyarrow 27.0.0. It was shared with other jobs: the 1-minute load
was 1.1, 1.4 and 2.0 when the runs started, and other processes ran during them. Which of Rust and polars came first
changed between runs. A separate check that started each process only when the rest of the machine was idle gave
the same picture: Rust 3.71 s and polars 3.78 s (median of 4), and on one CPU 8.23 s and 8.04 s.

An earlier version of this page had Rust ahead of polars, 1.28 s to 1.74 s. That baseline read every column as strings
and then cast it, which is not how polars is best used. It now gives the CSV reader the column types; pandas likewise
parses numbers directly instead of from strings. On train3 all three write the same values. Times here are not
comparable with the sections below, which come from a different machine.

## Before and after ADR 0005

Machine for the numbers below: cloud dev container, Intel Xeon @ 2.30 GHz, 4 logical CPUs,
Linux 6.18 x86_64, Rust 1.97.0 release build.
"Before" is `main` at `bf87186`, rebuilt and re-run on the same machine in the same session.

### End to end, train3, median of 5

| Implementation | Median wall (s) | Max wall (s) | Rows/s | Peak RSS (MiB) |
|---|---:|---:|---:|---:|
| Rust before (`bf87186`, 1 thread) | 2.79 | 2.88 | 171,357 | 152 |
| **Rust now (4 threads)** | **1.28** | 1.32 | **373,193** | 291 |

Whole HAI 21.03 (8 files, 1,323,608 rows) with `hai-cli ingest`: **9.22 s → 4.35 s**.
All 24 Parquet and manifest files are byte-identical before and after; `validation.md` differs
only in one reworded pointer line.

### Per stage (criterion, 600-row fixture, compared with `main` as a saved baseline)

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

### What changed and why it helped

| Change | Effect on train3 |
|---|---|
| Clinger fast path for decimals (`number.rs`), with fallback to `str::parse` | read stage 1.31 s → 0.98 s on one core |
| Parse chunks on N threads while one thread decompresses (`parallel.rs`) | parse cost spread over 3–4 cores |
| Encode Parquet columns of each row group in parallel (`write.rs`) | write 0.73 s → ~0.31 s |

## Against the standard

- **Per-core target (≥ 1M rows/s) not met.** The parse stage does ~450k rows/s per core
  (600 rows in 1.32 ms). End to end, gzip decompression on one thread (~0.7 s of the 1.28 s)
  is the floor on that machine; see `docs/ROADMAP.md`.
- **Memory:** 291 MiB peak on that machine (up to 359 MiB in the runs against Python), up from 152 MiB, because chunks (capped at 4 per thread) and a full
  row group are in flight at once. That is 1.2–1.4× the 250 MiB uncompressed input (budget 2×), and
  about 2.2× less than polars.
