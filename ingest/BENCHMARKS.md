# Ingest benchmarks

How to reproduce: `just fetch-hai && just bench-compare` (runs `ingest/bench/compare.py`).
Each implementation does the same work on one file: read the gzip CSV, parse KST times to UTC,
drop duplicate/out-of-order rows, count gaps, null NaN/inf, split labels into their own file,
write ZSTD Parquet. Every run is a fresh process; peak RSS comes from `wait4`.

## 2026-12-19, cloud dev container (commit before this PR's merge)

CPU: Intel Xeon @ 2.30 GHz. Rust 1.97.0, release build. polars 1.x and pandas 2.x from `uv`.
`hai-cli` is single-threaded; polars uses all 4 CPUs.

| Implementation | Median wall (s) | p90 wall (s) | Rows/s (median) | Peak RSS (MiB) |
|---|---:|---:|---:|---:|
| Rust (hai-cli) | 2.81 | 2.85 | 170,265 | 153 |
| Python (polars) | 1.71 | 1.80 | 279,845 | 1405 |
| Python (pandas) | 15.36 | 16.01 | 31,166 | 2158 |

Input: `hai-21.03/train3.csv.gz`, 478,801 rows × 84 columns, 64.8 MiB on disk (250 MiB as CSV).
Machine string: `Linux-6.18.44 x86_64, 4 logical CPUs, Python 3.13.18`.

### Per-stage (criterion, `cargo bench -p hai-ingest`, 600-row fixture)

| Stage | Throughput |
|---|---:|
| read (CSV → Arrow) | ~346k rows/s |
| validate | ~41M rows/s |
| end to end incl. gzip, Parquet, hashing (small file, fixed costs dominate) | ~84k rows/s |

## Reading these numbers

- **Target not met.** The standard asks for ≥ 1M rows/s per core; we are at ~170k on one core.
  The read stage (CSV + float parsing) is the bottleneck: validate is ~100× faster.
  That is exercise 3 in `README.md`.
- **Memory is the win today.** Rust peaks at 153 MiB on a 250 MiB CSV (target ≤ 2× input);
  polars uses ~9× more and pandas ~14× more, because they load the whole file.
- polars beats us on wall time by using 4 cores. Limited to one core (`POLARS_MAX_THREADS=1`,
  median of 3 runs) it took 3.96 s (121k rows/s), so per core Rust is about 1.4× faster today.

## Your Mac

Run `just bench-compare` on your Mac and add a section above with its CPU (`sysctl -n machdep.cpu.brand_string`).
